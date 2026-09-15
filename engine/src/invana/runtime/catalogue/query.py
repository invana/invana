"""The ask pipeline: question in, grounded answer out
(docs/for-developers/modules/ask/spec.md).

``translate_thought`` turns the question into a query, ``validate_query`` gates
it, ``execute_graph_query`` runs it, ``shape_for_canvas`` renders it, and
``verify_result`` checks the answer against what was asked.
"""

from __future__ import annotations

from fastapi import HTTPException

from invana.apps.graphs.query_service import QueryExecutionError, execute_query, resolve_query_language
from invana.apps.llm import LLMError
from invana.apps.llm.grounding import render_skills
from invana.apps.llm.translate import Clarification, _looks_read_only, nl_to_query
from invana.apps.sessions.transcript import (
    _values_from_result,
)
from invana.core.events import actions
from invana.core.events.services import current_trace_id, emit_event

# ── Contract ──────────────────────────────────────────────────────────────────
from invana.runtime.catalogue.contract import (
    NeedsInput,
    Out,
    RunVars,
    TaskContext,
    TaskFailure,
    _line_count,
    _plural,
    _provider_label,
    _query_failure,
    _report_ids,
    _sha,
    http_failure,
    labels_in,
    offered_skill_ids,
)
from invana.runtime.emissions import produce as produce_emission
from invana.runtime.emissions import to_dict as emission_to_dict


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
