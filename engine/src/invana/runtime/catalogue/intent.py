"""Steps that decide what the run is for
(docs/for-developers/modules/platform/features/runtime.md §2 planner).

``understand_intent`` reads the ask; ``plan_workflow`` selects or generates the
plan that answers it. The planning itself lives in ``runtime.planning`` — these
are the catalogue entries that call it.
"""

from __future__ import annotations

from fastapi import HTTPException

from invana.apps.agents.envelope import PlanRejected
from invana.apps.graphs.query_service import QueryExecutionError, execute_query
from invana.apps.llm import LLMError
from invana.apps.llm.grounding import render_skills
from invana.apps.llm.intent import OutOfScope, understand
from invana.apps.llm.planner import generate_plan
from invana.apps.llm.translate import Clarification
from invana.apps.sessions.transcript import _values_from_result

# ── Contract ──────────────────────────────────────────────────────────────────
from invana.runtime.catalogue.contract import (
    CannotAnswer,
    NeedsInput,
    Out,
    RunVars,
    TaskContext,
    TaskFailure,
    _plural,
    _provider_label,
    _report_ids,
    offered_skill_ids,
)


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
    from invana.runtime.planning import resolve_plan, select_template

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
