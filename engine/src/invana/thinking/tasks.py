"""The tasks a thinking is made of (docs/for-developers/modules/ask/spec.md task contract, trimmed to the MVP).

Each task takes the run's shared ``RunVars`` and a ``TaskContext`` (a DB session
for this step, the graph manager, the emitter, the step row) and either returns
an ``Out`` (what the step row shows + what the next task needs), raises
``NeedsInput`` (the model asked back — the thinking suspends, docs/for-developers/modules/ask/spec.md pause /
resume) or raises ``TaskFailure`` carrying a failure **class**
(docs/for-developers/modules/ask/features/when-it-cannot-answer.md) so
the runtime can decide between retry, diagnose and stop.

The bodies are today's ``sessions.services`` orchestration, split at the task
boundaries; user-facing output goes through ``ctx.emit`` (rule 2 of the task
contract), the return value is for the next task.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.envelope import PlanRejected
from invana.apps.agents.models import Agent
from invana.apps.graphs.manager import GraphConnectionManager
from invana.apps.graphs.models import Graph
from invana.apps.graphs.query_service import QueryExecutionError, execute_query, resolve_query_language
from invana.apps.graphs.schemas import QueryResponse
from invana.apps.llm import LLMError
from invana.apps.llm.grounding import render_skills
from invana.apps.llm.intent import Intent, OutOfScope, understand
from invana.apps.llm.planner import generate_plan
from invana.apps.llm.propose import ModelProposal, propose_model, validate_proposal
from invana.apps.llm.translate import Clarification, _looks_read_only, nl_to_query
from invana.apps.llm_providers.models import LLMProvider
from invana.apps.modeller.models import GraphModel, GraphVersion
from invana.apps.modeller.store import ModelStore
from invana.apps.sessions.models import Session
from invana.apps.sessions.reconcile import reconcile_proposal
from invana.apps.sessions.services import (
    _assemble_history,
    _ensure_model_and_draft,
    _grounding_version,
    _values_from_result,
)
from invana.apps.skills.models import Skill
from invana.apps.work.models import Task as WorkTask
from invana.core.events import actions
from invana.core.events.models import ActorKind
from invana.core.events.services import current_trace_id, emit_event
from invana.graph.connectors.base.exceptions import QueryErrorCategory
from invana.thinking.emissions import produce as produce_emission
from invana.thinking.emissions import to_dict as emission_to_dict
from invana.thinking.models import Thinking, ThinkingStep
from invana.thinking.stream import Emitter

# ── Contract ──────────────────────────────────────────────────────────────────


class TaskFailure(Exception):
    """A task failed. ``cls`` is the failure class from
    docs/for-developers/modules/ask/features/when-it-cannot-answer.md that decides the response.

    ``cause`` is the machine code for the diagnosis, ``message`` the user-facing
    sentence, ``evidence`` the structured facts it was derived from.
    """

    def __init__(
        self,
        *,
        cls: str,
        cause: str,
        message: str,
        short: str | None = None,
        evidence: dict | None = None,
        raw: str | None = None,
    ) -> None:
        super().__init__(message)
        self.cls = cls
        self.cause = cause
        self.message = message
        self.short = short or message
        self.evidence = evidence or {}
        self.raw = raw


class NeedsInput(Exception):
    """The model asked a question instead of answering
    (docs/for-developers/modules/ask/features/clarifying-questions.md)."""

    def __init__(self, *, question: str, options: list[str]) -> None:
        super().__init__(question)
        self.question = question
        self.options = options


class CannotAnswer(Exception):
    """The ask is outside this graph — a legitimate outcome, not a failure.

    The thinking **succeeds**: promise #4 is that Invana says so, visibly
    styled as *not* an answer, rather than inventing one or erroring. Raised by
    *Understand*, so the judgement lands before any query is written.
    """

    def __init__(self, *, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(slots=True)
class Out:
    detail: str
    input: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)
    tokens_in: int | None = None
    tokens_out: int | None = None


@dataclass(slots=True)
class RunVars:
    """Everything the tasks of one run read and write."""

    graph: Graph
    sess: Session
    actor_id: str
    encryption_key: str
    user_message_id: str
    user_seq: int
    assistant_message_id: str
    mode: str  # "nl" | "ql"
    prompt: str
    # : On a resumed run (docs/for-developers/modules/ask/features/streaming-and-the-workflow.md) the question this pass
    # answers — ``prompt``
    #: is then the user's answer to it. Recorded in the step's input digest so
    #: every round of a multi-question clarification is auditable on its own.
    answering: str | None = None
    language: str | None = None
    timeout_s: float | None = None
    parameters: dict | None = None
    provider: LLMProvider | None = None
    history: list[dict] = field(default_factory=list)
    grounding: GraphVersion | None = None
    # The prose the agent carries into every prompt (docs/for-developers/modules/ask/features/reasoning-trace.md).
    # ``skills`` is
    # the rows; ``skill_names`` maps a model's self-reported name back to an id
    # so ``skills_applied`` stores ids like ``skills_offered`` does.
    skills: list[Skill] = field(default_factory=list)
    instructions: str = ""
    # The agent this run thinks through, and the envelope that bounds it.
    agent: Any = None
    envelope: Any = None
    thinking: Thinking | None = None
    # understand →
    intent: Intent | None = None
    # plan →
    plan_steps: list = field(default_factory=list)
    plan_source: str | None = None
    # verify →
    verdict: str | None = None
    # delegation → the children this run opened, and what they emitted (R2:
    # the parent reads the child's stream, never its return value)
    spawned: list[str] = field(default_factory=list)
    delegated: list[dict] = field(default_factory=list)
    # understand →
    query: str | None = None
    query_language: str | None = None
    via: str | None = None
    llm_ms: float | None = None
    rationale: str | None = None
    # execute / project →
    result: QueryResponse | None = None
    nodes: int = 0
    edges: int = 0
    summary: str | None = None
    # modeller
    model: GraphModel | None = None
    draft: GraphVersion | None = None
    proposal: ModelProposal | None = None
    counts: dict[str, int] | None = None


@dataclass(slots=True)
class TaskContext:
    db: AsyncSession
    manager: GraphConnectionManager
    emitter: Emitter
    step: ThinkingStep
    #: Set by the Plan step so the runtime can queue the rows the plan asks
    #: for; the runtime reads it after the step settles.
    planned: list | None = None
    #: The runtime, so a ``delegate`` step can start its child. Typed loosely
    #: to keep the task layer from importing the adapter it runs under.
    runtime: Any = None

    async def emit(self, kind: str, payload: dict | None = None) -> None:
        await self.emitter.emit(kind, payload, idem_key=f"{self.step.id}:{kind}")

    async def progress(self, detail: str) -> None:
        """Update the step row's one-liner mid-flight and tell subscribers."""
        self.step.detail = detail[:255]
        await self.db.flush()
        await self.emitter.emit("step.progress", {"step_id": self.step.id, "detail": self.step.detail})


# ── Helpers ───────────────────────────────────────────────────────────────────


def _provider_label(p: LLMProvider) -> str:
    return f"{p.provider.value} · {p.model_id}"


def _line_count(text: str) -> int:
    return text.count("\n") + 1


_CYPHER_LABEL = re.compile(r":\s*`?([A-Za-z_][A-Za-z0-9_]*)`?")
_GREMLIN_LABEL = re.compile(r"hasLabel\(\s*['\"]([^'\"]+)['\"]")


def labels_in(query: str, language: str | None) -> list[str]:
    """Best-effort label scan for the Validate step's description."""
    pattern = _GREMLIN_LABEL if language == "gremlin" else _CYPHER_LABEL
    seen: list[str] = []
    for m in pattern.finditer(query):
        name = m.group(1)
        if name not in seen:
            seen.append(name)
        if len(seen) >= 6:
            break
    return seen


# The connection/config codes ``query_service`` raises carry a machine code and
# no prose, so each needs a sentence of its own here.
_HTTP_MESSAGES = {
    "no_connection": "This graph has no graph connection yet.",
    "graph_not_active": "The graph connection is not active right now.",
    "unsupported_query_language": "The connection speaks neither Cypher nor Gremlin.",
}


def http_failure(exc: HTTPException) -> TaskFailure:
    """A config/availability answer about the graph — never an engine defect.

    The detail is a machine code, so a missing ``message`` must not fall
    through to ``str(detail)``: the reader would get a Python dict where a
    sentence belongs.
    """
    detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
    code = str(detail.get("error") or "")
    message = str(detail.get("message") or _HTTP_MESSAGES.get(code) or "The graph connection is not available.")
    if code == "read_only_graph":
        return TaskFailure(cls="blocked", cause="query_not_read_only", message=message, short="not read-only")
    return TaskFailure(
        cls="blocked", cause="db_unreachable", message=message, short="no connection", evidence={"error": code}
    )


def _query_failure(exc: QueryExecutionError, *, query: str, mode: str) -> TaskFailure:
    if exc.category == QueryErrorCategory.TIMEOUT:
        return TaskFailure(
            cls="transient",
            cause="timeout",
            message="The graph did not answer in time.",
            short="timeout",
            evidence={"generated_query": query, "error": str(exc)},
            raw=str(exc),
        )
    if exc.category == QueryErrorCategory.SYNTAX:
        return TaskFailure(
            cls="repairable",
            cause="query_invalid",
            message=(
                "I couldn't turn that into a query the graph accepts."
                if mode == "nl"
                else f"The graph rejected the query: {exc}"
            ),
            short="query rejected",
            evidence={"generated_query": query, "error": str(exc)},
            raw=str(exc),
        )
    return TaskFailure(
        cls="transient",
        cause="db_error",
        message="The graph returned an error." if mode == "nl" else str(exc),
        short="graph error",
        evidence={"generated_query": query, "error": str(exc)},
        raw=str(exc),
    )


# ── nl-query / ql-query ───────────────────────────────────────────────────────


async def translate_thought(ctx: TaskContext, v: RunVars) -> Out:
    """NL → grounded query via the bound provider (docs/for-developers/modules/ask/features/ask-in-natural-language.md);
    asks back when ambiguous (docs/for-developers/modules/ask/features/clarifying-questions.md).

    A compound plan runs this step more than once, each time with its own
    ``ask`` — one sub-question per step, so *Translate A* and *Translate B* are
    two rows a reader can tell apart rather than one row that did two things.
    """
    assert v.provider is not None
    ask = str((ctx.step.args or {}).get("ask") or "").strip() or v.prompt
    ctx.step.skills_offered = offered_skill_ids(v)
    turns = len(v.history) // 2
    await ctx.progress(f"{_provider_label(v.provider)} · reading {turns} prior turn{'' if turns == 1 else 's'}")
    try:
        language = v.language or (await resolve_query_language(ctx.db, graph=v.graph, manager=ctx.manager)).value
    except HTTPException as exc:
        raise http_failure(exc) from exc
    try:
        generated = await nl_to_query(
            provider=v.provider,
            prompt=ask,
            language=language,
            version=v.grounding,
            encryption_key=v.encryption_key,
            skills=render_skills(v.skills),
            instructions=v.instructions,
            history=v.history,
            **({"timeout_s": v.timeout_s} if v.timeout_s is not None else {}),
        )
    except LLMError as exc:
        raise TaskFailure(
            cls="blocked", cause="llm_failed", message=exc.message, short="model error", raw=exc.message
        ) from exc

    v.via = _provider_label(v.provider)
    v.llm_ms = generated.duration_ms
    usage = generated.usage

    if isinstance(generated, Clarification):
        options = list(generated.options)
        if generated.options_query:
            try:
                opt_result = await execute_query(
                    ctx.db,
                    graph=v.graph,
                    manager=ctx.manager,
                    query=generated.options_query,
                    parameters=None,
                    actor_id=v.actor_id,
                    session_id=v.sess.id,
                    timeout_s=v.timeout_s,
                )
                fetched = _values_from_result(opt_result)
                if fetched:
                    options = fetched
            except (QueryExecutionError, HTTPException):
                pass  # keep the fixed options / question-only
        await emit_event(
            ctx.db,
            action=actions.LLM_TRANSLATE,
            target_kind=actions.TARGET_SESSION,
            target_id=v.sess.id,
            graph_id=v.graph.id,
            actor_id=v.actor_id,
            details={
                "provider": v.provider.provider.value,
                "model_id": v.provider.model_id,
                "action": "clarify",
                "question": generated.question,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "duration_ms": round(generated.duration_ms),
            },
            trace_id=current_trace_id(),
        )
        ctx.step.tokens_in, ctx.step.tokens_out = usage.input_tokens, usage.output_tokens
        ctx.step.input = {
            "prompt": v.prompt,
            "answering": v.answering,
            "context_turns": turns,
            "model": v.via,
        }
        ctx.step.output = {"question": generated.question, "options": options}
        raise NeedsInput(question=generated.question, options=options)

    v.query = generated.query
    v.query_language = generated.language
    v.rationale = generated.rationale or None
    ctx.step.skills_applied = _report_ids(v, generated.skills_applied)
    if generated.rationale:
        await ctx.emit("reasoning", {"text": generated.rationale})
    await ctx.emit(
        "query.proposed",
        {"query": generated.query, "language": generated.language, "rationale": generated.rationale, "via": v.via},
    )
    await emit_event(
        ctx.db,
        action=actions.LLM_TRANSLATE,
        target_kind=actions.TARGET_SESSION,
        target_id=v.sess.id,
        graph_id=v.graph.id,
        actor_id=v.actor_id,
        details={
            "provider": v.provider.provider.value,
            "model_id": v.provider.model_id,
            "language": generated.language,
            "generated_query": generated.query,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "duration_ms": round(generated.duration_ms),
        },
        trace_id=current_trace_id(),
    )
    return Out(
        detail=f"proposed {generated.language.title()} · {_line_count(generated.query)} line"
        f"{'' if _line_count(generated.query) == 1 else 's'}",
        input={
            "prompt": v.prompt,
            "answering": v.answering,
            "schema": getattr(v.grounding, "id", None),
            "context_turns": turns,
            "model": v.via,
            "timeout_s": v.timeout_s,
        },
        output={
            "query": generated.query,
            "language": generated.language,
            "rationale": generated.rationale,
            "ask": ask,
        },
        tokens_in=usage.input_tokens,
        tokens_out=usage.output_tokens,
    )


async def validate_query(ctx: TaskContext, v: RunVars) -> Out:
    """A query is never run unvalidated — the read-only check, as a step on the record.

    ``args.query`` lets a compound plan validate *this branch's* query rather
    than whatever the last translate step happened to leave behind; the
    binding was resolved before dispatch, so by here it is a literal.
    """
    query = str((ctx.step.args or {}).get("query") or "") or v.query or v.prompt
    v.query = query
    if v.query_language is None:
        # The check is textual — when the connection can't tell us the dialect,
        # default to Cypher's markers and let Execute report the connection.
        try:
            v.query_language = (
                v.language or (await resolve_query_language(ctx.db, graph=v.graph, manager=ctx.manager)).value
            )
        except HTTPException:
            v.query_language = v.language or "cypher"
    if not _looks_read_only(query, v.query_language):
        raise TaskFailure(
            cls="blocked",
            cause="query_not_read_only",
            message="That query would write to the graph — Invana only runs read-only queries.",
            short="not read-only",
            evidence={"generated_query": query},
        )
    labels = labels_in(query, v.query_language)
    return Out(
        detail="read-only ✓" + (f" · {', '.join(labels)}" if labels else ""),
        input={"query_sha": _sha(query), "language": v.query_language},
        output={"verdict": "read-only", "labels": labels},
    )


async def execute_graph_query(ctx: TaskContext, v: RunVars) -> Out:
    """Run the query against the bound connection; the result rides the stream.

    ``read_only`` arrives pinned by the envelope, not chosen by the plan — the
    validator rejects any plan that tries to unset it. The textual check in
    *Validate* and the connection's own guard are the deeper backstops.
    """
    bound = str((ctx.step.args or {}).get("query") or "")
    if bound:
        v.query = bound
    assert v.query is not None
    await ctx.progress("waiting for the graph")
    try:
        result = await execute_query(
            ctx.db,
            graph=v.graph,
            manager=ctx.manager,
            query=v.query,
            parameters=v.parameters,
            actor_id=v.actor_id,
            session_id=v.sess.id,
            timeout_s=v.timeout_s,
        )
    except HTTPException as exc:
        raise http_failure(exc) from exc
    except QueryExecutionError as exc:
        raise _query_failure(exc, query=v.query, mode=v.mode) from exc
    v.result = result
    v.query_language = result.query_language
    # One emission carrying the whole result today; ``graph.delta`` batches
    # arrive when the connector streams (docs/for-developers/modules/ask/spec.md build step 8).
    await ctx.emit("result", {"result": result.model_dump(), "message_id": v.assistant_message_id})
    rows = result.row_count
    return Out(
        detail=f"{rows} row{'' if rows == 1 else 's'} · {result.execution_time_ms}ms",
        input={"query_sha": _sha(v.query), "timeout_s": v.timeout_s, "parameters": bool(v.parameters)},
        output={"rows": rows, "execution_time_ms": result.execution_time_ms, "result_type": result.result_type},
    )


async def shape_for_canvas(ctx: TaskContext, v: RunVars) -> Out:
    """Project: records become an **emission**, through a template.

    This is the `project` step of the pipeline
    (docs/for-developers/modules/ask/features/the-answer-surface.md). It declares the
    emission's kind (AS2) by asking the chosen template what surface it produces,
    writes the emission as a row so the answer survives a reload (AS10), and
    carries the citation — the query and the record count — with it (AS3).

    The offer list travels on the stream frame so the emission header's picker can
    show every other template that would render these same records, and the reason
    the rest cannot (P10) — without re-running anything (P5).
    """
    assert v.result is not None
    r = v.result
    v.nodes = len(r.data.nodes) if r.data else 0
    v.edges = len(r.data.edges) if r.data else 0

    emission, offers, shape = await produce_emission(
        ctx.db,
        thinking_id=ctx.step.thinking_id,
        graph_id=v.graph.id,
        result=r,
        query=v.query,
        message_id=v.assistant_message_id,
        step_id=ctx.step.id,
        intent=v.prompt,
    )
    await ctx.emit("emission", emission_to_dict(emission, offers=offers))

    if emission.kind == "empty":
        # Zero rows is an answer — "the graph does not hold this" — worded as one
        # rather than drawn as a blank table (AS7).
        v.summary = emission.payload.get("statement", "")
        detail = "nothing held → the empty answer"
    elif r.result_type == "graph":
        v.summary = f"Returned {_plural(v.nodes, 'node')} and {_plural(v.edges, 'relationship')}."
        detail = f"{_plural(v.nodes, 'node')} · {_plural(v.edges, 'relationship')} → canvas"
    else:
        v.summary = f"Returned {_plural(r.row_count, 'row')}."
        detail = f"{r.row_count} row{'' if r.row_count == 1 else 's'} → {emission.kind}"

    return Out(
        detail=detail,
        output={
            "nodes": v.nodes,
            "edges": v.edges,
            "result_type": r.result_type,
            "emission_id": emission.id,
            "emission_kind": emission.kind,
            # NULL when no template chose it — the header says "no template"
            # rather than naming a default so the row looks complete (AS9).
            "template_id": emission.template_id,
            "single_value": shape.is_single_value,
        },
    )


# ── modeller-generate ─────────────────────────────────────────────────────────


async def understand_ask(ctx: TaskContext, v: RunVars) -> Out:
    """Resolve the modeller draft and the turns to replay (docs/for-developers/modules/ask/spec.md)."""
    assert v.provider is not None
    v.model, v.draft = await _ensure_model_and_draft(ctx.db, sess=v.sess, graph=v.graph, prompt=v.prompt)
    turns = len(v.history) // 2
    return Out(
        detail=f"{_provider_label(v.provider)} · draft of {v.model.name} · {_plural(turns, 'prior turn')}",
        input={"prompt": v.prompt, "model_id": v.model.id, "draft_version_id": v.draft.id, "context_turns": turns},
    )


async def propose_model_task(ctx: TaskContext, v: RunVars) -> Out:
    assert v.provider is not None and v.draft is not None
    await ctx.progress(f"{_provider_label(v.provider)} · proposing node and edge types")
    try:
        proposal = await propose_model(
            provider=v.provider,
            prompt=v.prompt,
            version=v.draft,
            encryption_key=v.encryption_key,
            history=v.history,
            **({"timeout_s": v.timeout_s} if v.timeout_s is not None else {}),
        )
    except LLMError as exc:
        raise TaskFailure(
            cls="blocked", cause="llm_failed", message=exc.message, short="model error", raw=exc.message
        ) from exc
    v.via = _provider_label(v.provider)
    v.llm_ms = proposal.duration_ms
    usage = proposal.usage
    if isinstance(proposal, Clarification):
        await emit_event(
            ctx.db,
            action=actions.LLM_TRANSLATE,
            target_kind=actions.TARGET_SESSION,
            target_id=v.sess.id,
            graph_id=v.graph.id,
            actor_id=v.actor_id,
            details={
                "provider": v.provider.provider.value,
                "model_id": v.provider.model_id,
                "action": "clarify",
                "question": proposal.question,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "duration_ms": round(proposal.duration_ms),
            },
            trace_id=current_trace_id(),
        )
        ctx.step.tokens_in, ctx.step.tokens_out = usage.input_tokens, usage.output_tokens
        raise NeedsInput(question=proposal.question, options=list(proposal.options))
    v.proposal = proposal
    if proposal.summary:
        await ctx.emit("reasoning", {"text": proposal.summary})
    n, e = len(proposal.node_types), len(proposal.edge_types)
    return Out(
        detail=f"proposed {n} node type{'' if n == 1 else 's'} · {e} edge type{'' if e == 1 else 's'}",
        output={
            "node_types": [t["name"] for t in proposal.node_types],
            "edge_types": [t["name"] for t in proposal.edge_types],
            "summary": proposal.summary,
        },
        tokens_in=usage.input_tokens,
        tokens_out=usage.output_tokens,
    )


async def validate_proposal_task(ctx: TaskContext, v: RunVars) -> Out:
    """Referential integrity before any draft mutation (docs/for-developers/modules/ask/spec.md), then reconcile into
    the draft."""
    assert v.proposal is not None and v.draft is not None and v.model is not None and v.provider is not None
    existing = {nt.name for nt in v.draft.node_types}
    try:
        validate_proposal(v.proposal, existing_node_type_names=existing)
    except LLMError as exc:
        raise TaskFailure(
            cls="repairable", cause="proposal_invalid", message=exc.message, short="proposal rejected", raw=exc.message
        ) from exc
    v.counts = await reconcile_proposal(ctx.db, store=ModelStore(), version=v.draft, proposal=v.proposal)
    await emit_event(
        ctx.db,
        action=actions.MODEL_GENERATE,
        target_kind=actions.TARGET_SESSION,
        target_id=v.sess.id,
        graph_id=v.graph.id,
        actor_id=v.actor_id,
        details={
            "provider": v.provider.provider.value,
            "model_id": v.provider.model_id,
            "model_id_target": v.model.id,
            "node_type_count": v.counts["node_types"],
            "edge_type_count": v.counts["edge_types"],
            "property_key_count": v.counts["property_keys"],
            "input_tokens": v.proposal.usage.input_tokens,
            "output_tokens": v.proposal.usage.output_tokens,
            "latency_ms": round(v.proposal.duration_ms),
        },
        trace_id=current_trace_id(),
    )
    c = v.counts
    added = [
        f"{c[k]} {label}{'' if c[k] == 1 else 's'}"
        for k, label in (("node_types", "node type"), ("edge_types", "edge type"), ("property_keys", "property key"))
        if c[k]
    ]
    return Out(
        detail=("added " + ", ".join(added)) if added else "no new types · refined existing ones",
        output={"counts": c, "draft_version_id": v.draft.id},
    )


# ── understand · plan · verify (docs/for-developers/modules/agents/spec.md / D-C / D-D) ───────────────


def offered_skill_ids(v: RunVars) -> list[str]:
    """What prompt assembly is about to put in front of the model.

    Recorded on the step **before** the call, because *offered* is a fact about
    the prompt — it stays true whether or not the model says anything about it.
    """
    return [s.id for s in v.skills]


def _report_ids(v: RunVars, names: list[str]) -> list[str]:
    """Map the model's self-reported skill names back to ids.

    A name the graph does not have is dropped rather than stored: a report
    about a skill that was never offered is noise, not evidence.
    """
    by_name = {s.name.lower(): s.id for s in v.skills}
    return [by_name[n.lower()] for n in names if n.lower() in by_name]


async def understand_intent(ctx: TaskContext, v: RunVars) -> Out:
    """What the ask means here — before a single character of query is written.

    Three outcomes, and the two that are not "understood" are the point of the
    step existing: a clarification settles *before* a plan is made, and
    *cannot answer* becomes a judgement about the graph's boundary rather than
    something discovered after an empty result.
    """
    assert v.provider is not None
    ctx.step.skills_offered = offered_skill_ids(v)
    await ctx.progress(f"{_provider_label(v.provider)} · reading the ask against the model")
    try:
        outcome = await understand(
            provider=v.provider,
            prompt=v.prompt,
            version=v.grounding,
            encryption_key=v.encryption_key,
            instructions=v.instructions,
            skills=render_skills(v.skills),
            history=v.history,
            **({"timeout_s": v.timeout_s} if v.timeout_s is not None else {}),
        )
    except LLMError as exc:
        raise TaskFailure(
            cls="blocked", cause="llm_failed", message=exc.message, short="model error", raw=exc.message
        ) from exc

    v.via = _provider_label(v.provider)
    v.llm_ms = (v.llm_ms or 0) + outcome.duration_ms
    usage = outcome.usage

    if isinstance(outcome, OutOfScope):
        # The thinking **succeeds** — "I can't answer that" is an outcome, not
        # a failure (promise #4). The plan never happens, and the trace says why.
        v.summary = outcome.reason
        await ctx.emit("cannot_answer", {"reason": outcome.reason, "stage": "understand"})
        raise CannotAnswer(reason=outcome.reason)

    if isinstance(outcome, Clarification):
        options = await _resolve_options(ctx, v, outcome)
        ctx.step.tokens_in = usage.input_tokens if usage else None
        ctx.step.tokens_out = usage.output_tokens if usage else None
        ctx.step.output = {"question": outcome.question, "options": options}
        raise NeedsInput(question=outcome.question, options=options)

    v.intent = outcome
    ctx.step.skills_applied = _report_ids(v, outcome.skills_applied)
    refs = ", ".join(outcome.refs[:4])
    return Out(
        detail=f"{outcome.kind.replace('_', ' ')}" + (f" · {refs}" if refs else ""),
        input={"prompt": v.prompt, "answering": v.answering, "model": v.via},
        output=outcome.as_dict(),
        tokens_in=usage.input_tokens if usage else None,
        tokens_out=usage.output_tokens if usage else None,
    )


async def plan_workflow(ctx: TaskContext, v: RunVars) -> Out:
    """Serve the intent: match a template, or compose one.

    The common case costs **no LLM call** — a `single_query` intent is the
    seeded tail, and a QL ask is that tail minus translation. The model plans
    only when the intent's shape has no library entry, and whatever it proposes
    is validated against the envelope before a single step is queued.
    """
    from invana.thinking.planning import resolve_plan, select_template

    envelope = v.envelope
    assert envelope is not None
    intent_kind = v.intent.kind if v.intent else ("typed_query" if v.mode == "ql" else "single_query")

    template = select_template(envelope=envelope, ask_kind=v.mode, intent_kind=intent_kind)
    if template is not None:
        steps, source = resolve_plan(
            envelope=envelope,
            raw_steps=[dict(s) for s in template.steps],
            source=f"template:{template.ref}",
        )
        v.plan_steps, v.plan_source = steps, source
        ctx.planned = steps
        return Out(
            detail=f"template {template.key}@{template.version} · {_plural(len(steps), 'step')} · no LLM",
            input={"intent": intent_kind, "ask_kind": v.mode},
            output={"source": source, "steps": [s.as_dict() for s in steps]},
        )

    # No template fits — the model plans, inside the envelope.
    if v.provider is None:
        raise TaskFailure(
            cls="blocked",
            cause="no_provider",
            message="No LLM provider is bound to this agent, and no template fits this ask.",
            short="no provider",
        )
    ctx.step.skills_offered = offered_skill_ids(v)
    await ctx.progress(f"{_provider_label(v.provider)} · composing a workflow")
    errors: list[str] | None = None
    # one proposal, one repair — that budget, one level up
    # (docs/for-developers/modules/ask/features/when-it-cannot-answer.md)
    for attempt in range(2):
        try:
            proposed = await generate_plan(
                provider=v.provider,
                intent=v.intent.as_dict() if v.intent else {"kind": intent_kind, "summary": v.prompt},
                prompt=v.prompt,
                allowed=sorted(envelope.allow),
                max_steps=envelope.max_steps,
                pins=envelope.pins,
                encryption_key=v.encryption_key,
                repair_errors=errors,
                **({"timeout_s": v.timeout_s} if v.timeout_s is not None else {}),
            )
        except LLMError as exc:
            raise TaskFailure(
                cls="blocked", cause="llm_failed", message=exc.message, short="model error", raw=exc.message
            ) from exc
        v.llm_ms = (v.llm_ms or 0) + proposed.duration_ms
        try:
            steps, source = resolve_plan(envelope=envelope, raw_steps=proposed.steps, source="generated")
        except PlanRejected as rejected:
            errors = rejected.errors
            if attempt == 0:
                await ctx.emit("plan.rejected", {"errors": errors, "attempt": attempt + 1})
                continue
            raise TaskFailure(
                cls="repairable",
                cause="plan_invalid",
                message="I couldn't compose a workflow for that inside this agent's limits.",
                short="plan rejected",
                evidence={"errors": errors},
            ) from rejected
        v.plan_steps, v.plan_source = steps, source
        ctx.planned = steps
        usage = proposed.usage
        return Out(
            detail=f"generated · {_plural(len(steps), 'step')}",
            input={"intent": intent_kind, "allowed": sorted(envelope.allow)},
            output={"source": source, "rationale": proposed.rationale, "steps": [s.as_dict() for s in steps]},
            tokens_in=usage.input_tokens if usage else None,
            tokens_out=usage.output_tokens if usage else None,
        )
    raise TaskFailure(cls="defect", cause="internal", message="The planner returned nothing.", short="no plan")


async def verify_result(ctx: TaskContext, v: RunVars) -> Out:
    """Did the plan serve the intent? **Deterministic first** (docs/for-developers/modules/agents/spec.md).

    The intent carries an expected shape and the types it is about; the result
    either matches or it does not. No LLM judge — a self-report about whether
    an answer is good is not evidence, and this step exists to turn "silent
    empty result" into a visible outcome.
    """
    checks: list[dict] = []
    intent = v.intent

    if v.result is not None:
        rows = v.result.row_count
        checks.append({"check": "rows", "ok": rows > 0, "detail": f"{rows} row{'' if rows == 1 else 's'}"})
        if intent and intent.refs:
            haystack = (v.query or "").lower()
            missing = [r for r in intent.refs if r.lower() not in haystack]
            checks.append(
                {
                    "check": "types",
                    "ok": not missing,
                    "detail": "all present" if not missing else f"missing {', '.join(missing)}",
                }
            )
        if intent and intent.expects:
            got = {"graph" if v.nodes or v.edges else "table"}
            wanted = set(intent.expects) & {"graph", "table"}
            checks.append(
                {
                    "check": "shape",
                    "ok": not wanted or bool(wanted & got),
                    "detail": f"expected {', '.join(sorted(wanted)) or 'any'} · got {', '.join(sorted(got))}",
                }
            )
    elif v.proposal is not None:
        checks.append({"check": "proposal", "ok": True, "detail": "model draft staged"})
    else:
        checks.append({"check": "result", "ok": False, "detail": "nothing was produced"})

    failed = [c for c in checks if not c["ok"]]
    served = "yes" if not failed else ("partial" if len(failed) < len(checks) else "no")
    v.verdict = served
    await ctx.emit("plan.verified", {"served": served, "evidence": checks})
    return Out(
        detail={"yes": "served", "partial": "partial", "no": "not served"}[served]
        + (f" · {failed[0]['detail']}" if failed else ""),
        input={"intent": intent.as_dict() if intent else None},
        output={"served": served, "evidence": checks},
    )


async def _resolve_options(ctx: TaskContext, v: RunVars, clarification: Clarification) -> list[str]:
    """Turn an ``options_query`` into real choices, or fall back to the fixed ones.

    Grounded options come from the graph rather than the model, which is the
    difference between "pick one of these" and "pick one of these, probably".
    """
    options = list(clarification.options)
    if not clarification.options_query:
        return options
    try:
        result = await execute_query(
            ctx.db,
            graph=v.graph,
            manager=ctx.manager,
            query=clarification.options_query,
            parameters=None,
            actor_id=v.actor_id,
            session_id=v.sess.id if v.sess else None,
            timeout_s=v.timeout_s,
        )
        fetched = _values_from_result(result)
        if fetched:
            return fetched
    except (QueryExecutionError, HTTPException):
        pass
    return options


# ── delegation (docs/for-developers/modules/work/spec.md) — envelope-gated, bounds enforced here ─────────


async def spawn_agent(ctx: TaskContext, v: RunVars) -> Out:
    """Create a helper agent under this agent's ceiling.

    Nothing about this step trusts the model: the name and the brief come from
    the plan, and every limit that matters — depth, fan-out, allow-list,
    skills, budget, LLM — is computed from the parent's row.
    """
    from invana.thinking.delegation import BoundExceeded, spawn

    if v.agent is None or v.thinking is None:
        raise TaskFailure(cls="defect", cause="internal", message="No agent is bound to this run.", short="no agent")
    args = ctx.step.args or {}
    try:
        child = await spawn(
            ctx.db,
            parent=v.agent,
            thinking=v.thinking,
            name=str(args.get("name") or "Helper"),
            instructions=str(args.get("instructions") or ""),
            requested={
                "allow": args.get("allow"),
                "skill_ids": args.get("skill_ids"),
                "budget": args.get("budget"),
                "llm_config_id": args.get("llm_config_id"),
            },
            lifetime=str(args.get("lifetime") or "ephemeral"),
        )
    except BoundExceeded as exc:
        raise TaskFailure(cls="blocked", cause="bound_exceeded", message=str(exc), short="not allowed") from exc
    v.spawned.append(child.id)
    depth = await _depth(ctx.db, child)
    await ctx.emit("agent.spawned", {"agent_id": child.id, "name": child.name, "lifetime": child.lifetime})
    return Out(
        detail=f'→ "{child.name}" ({child.lifetime} · depth {depth})',
        input={"requested_name": args.get("name")},
        output={"agent_id": child.id, "name": child.name, "depth": depth},
    )


async def delegate(ctx: TaskContext, v: RunVars) -> Out:
    """Open a thinking under a child agent and wait for it.

    The parent step stays *running* while the child works, and the child's rows
    nest under it on the card — which is the whole reason a delegation is a
    child *thinking* rather than a hidden sub-call.
    """
    from invana.thinking.delegation import await_children
    from invana.thinking.services import open_task_thinking

    if v.thinking is None:
        raise TaskFailure(cls="defect", cause="internal", message="No thinking is bound.", short="internal")
    args = ctx.step.args or {}
    agent_id = str(args.get("agent_id") or "") or (v.spawned[-1] if v.spawned else "")
    if not agent_id:
        raise TaskFailure(
            cls="blocked", cause="no_child", message="Nothing to delegate to — no agent was spawned.", short="no child"
        )
    child_agent = await ctx.db.get(Agent, agent_id)
    if child_agent is None or child_agent.graph_id != v.graph.id:
        raise TaskFailure(cls="blocked", cause="no_child", message="That agent is not in this graph.", short="no child")

    body = str(args.get("body") or v.prompt)
    task = await ctx.db.get(WorkTask, v.thinking.task_id) if v.thinking.task_id else None
    if task is None:
        raise TaskFailure(
            cls="blocked",
            cause="no_task",
            message="Delegation needs a task to hang the child's work off.",
            short="no task",
        )
    child_thinking = await open_task_thinking(
        ctx.db,
        graph=v.graph,
        task=task,
        agent=child_agent,
        on_behalf_of_user_id=v.thinking.on_behalf_of_user_id or v.actor_id,
        body=body,
        parent_thinking_id=v.thinking.id,
        delegated_by_step_id=ctx.step.id,
    )
    ctx.step.child_thinking_id = child_thinking.id
    await emit_event(
        ctx.db,
        action=actions.THINKING_DELEGATE,
        target_kind=actions.TARGET_THINKING,
        target_id=child_thinking.id,
        graph_id=v.graph.id,
        task_id=v.thinking.task_id,
        thinking_id=v.thinking.id,
        thinking_step_id=ctx.step.id,
        actor_kind=ActorKind.agent,
        actor_id=v.agent.id if v.agent else None,
        on_behalf_of_user_id=v.thinking.on_behalf_of_user_id,
        details={"actor_name": v.agent.name if v.agent else None, "child_thinking_id": child_thinking.id},
        trace_id=current_trace_id(),
    )
    await ctx.db.commit()
    await ctx.emit("delegation.opened", {"child_thinking_id": child_thinking.id, "agent": child_agent.name})
    await ctx.progress(f"waits on {child_agent.name}")

    ctx.db.expire_all()
    runtime = ctx.runtime
    if runtime is not None:
        runtime.submit(child_thinking.id)
    outcomes = await await_children(ctx.db, thinking_ids=[child_thinking.id])
    outcome = outcomes[0]
    v.delegated.extend(outcome.emitted)
    if outcome.status != "succeeded":
        raise TaskFailure(
            cls="blocked",
            cause="delegation_failed",
            message=f"{child_agent.name} did not finish ({outcome.status}).",
            short=outcome.status,
            evidence={"child_thinking_id": child_thinking.id},
        )
    return Out(
        detail=f"{child_agent.name} · {_plural(len(outcome.emitted), 'emission')}",
        input={"agent_id": agent_id, "body": body[:200]},
        output={"child_thinking_id": child_thinking.id, "status": outcome.status},
    )


async def await_delegations(ctx: TaskContext, v: RunVars) -> Out:
    """Fan-in for a plan that delegated more than once before waiting."""
    from invana.thinking.delegation import await_children

    ids = [str(i) for i in ((ctx.step.args or {}).get("thinking_ids") or [])]
    if not ids and v.thinking is not None:
        rows = (
            (
                await ctx.db.execute(
                    select(ThinkingStep.child_thinking_id).where(
                        ThinkingStep.thinking_id == v.thinking.id,
                        ThinkingStep.child_thinking_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        ids = [r for r in rows if r]
    if not ids:
        return Out(detail="nothing to wait for")
    outcomes = await await_children(ctx.db, thinking_ids=ids)
    for outcome in outcomes:
        v.delegated.extend(outcome.emitted)
    failed = [o for o in outcomes if o.status != "succeeded"]
    if failed:
        raise TaskFailure(
            cls="blocked",
            cause="delegation_failed",
            message=f"{len(failed)} of {len(outcomes)} delegations did not finish.",
            short="child failed",
            evidence={"children": [o.thinking_id for o in failed]},
        )
    return Out(
        detail=f"{_plural(len(outcomes), 'child')} finished",
        output={"children": [{"thinking_id": o.thinking_id, "status": o.status} for o in outcomes]},
    )


async def create_task(ctx: TaskContext, v: RunVars) -> Out:
    """An agent writing down work for a child or for a human.

    Only inside a task-triggered thinking, and only as a **sub-task** of the
    current one — an agent that could create top-level tasks anywhere would be
    a way around the assignment seam.
    """
    from invana.apps.work.models import Task as WorkTaskModel

    if v.thinking is None or not v.thinking.task_id:
        raise TaskFailure(
            cls="blocked",
            cause="no_task",
            message="An agent may only create a sub-task of a task it is working.",
            short="no parent task",
        )
    parent = await ctx.db.get(WorkTaskModel, v.thinking.task_id)
    if parent is None:
        raise TaskFailure(cls="blocked", cause="no_task", message="The parent task is gone.", short="no parent task")
    args = ctx.step.args or {}
    child = WorkTaskModel(
        graph_id=v.graph.id,
        project_id=parent.project_id,
        parent_id=parent.id,
        title=str(args.get("title") or "Sub-task")[:255],
        body=str(args.get("body") or ""),
        created_by_kind="agent",
        created_by_id=v.agent.id if v.agent else None,
    )
    ctx.db.add(child)
    await ctx.db.flush()
    await emit_event(
        ctx.db,
        action=actions.TASK_CREATE,
        target_kind=actions.TARGET_TASK,
        target_id=child.id,
        graph_id=v.graph.id,
        project_id=child.project_id,
        task_id=child.id,
        thinking_id=v.thinking.id,
        actor_kind=ActorKind.agent,
        actor_id=v.agent.id if v.agent else None,
        on_behalf_of_user_id=v.thinking.on_behalf_of_user_id,
        details={"actor_name": v.agent.name if v.agent else None, "title": child.title, "parent_id": parent.id},
        trace_id=current_trace_id(),
    )
    return Out(detail=f'sub-task "{child.title}"', output={"task_id": child.id})


async def _depth(db: AsyncSession, agent) -> int:
    from invana.thinking.delegation import depth_of

    return await depth_of(db, agent)


# ── Registry + small helpers ─────────────────────────────────────────────────

TASKS = {
    "understand_intent": understand_intent,
    "spawn_agent": spawn_agent,
    "delegate": delegate,
    "await_delegations": await_delegations,
    "create_task": create_task,
    "plan_workflow": plan_workflow,
    "verify_result": verify_result,
    "translate_thought": translate_thought,
    "validate_query": validate_query,
    "execute_graph_query": execute_graph_query,
    "shape_for_canvas": shape_for_canvas,
    "understand_ask": understand_ask,
    "propose_model": propose_model_task,
    "validate_proposal": validate_proposal_task,
}


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()[:12]


async def load_grounding(db: AsyncSession, graph_id: str) -> GraphVersion | None:
    return await _grounding_version(db, graph_id)


def assemble_history(rows) -> list[dict]:
    return _assemble_history(rows)
