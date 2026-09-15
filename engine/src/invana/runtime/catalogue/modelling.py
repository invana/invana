"""Steps that propose and validate a graph model
(docs/for-developers/modules/connect-and-model/features/domain-models.md).
"""

from __future__ import annotations

from invana.apps.llm import LLMError
from invana.apps.llm.propose import propose_model, validate_proposal
from invana.apps.llm.translate import Clarification
from invana.apps.modeller.store import ModelStore
from invana.apps.sessions.managers import SessionManager
from invana.apps.sessions.reconcile import reconcile_proposal
from invana.core.events import actions
from invana.core.events.services import current_trace_id, emit_event

# ── Contract ──────────────────────────────────────────────────────────────────
from invana.runtime.catalogue.contract import (
    NeedsInput,
    Out,
    RunVars,
    TaskContext,
    TaskFailure,
    _plural,
    _provider_label,
)


async def understand_ask(ctx: TaskContext, v: RunVars) -> Out:
    """Resolve the modeller draft and the turns to replay (docs/for-developers/modules/ask/spec.md)."""
    assert v.provider is not None
    v.model, v.draft = await SessionManager()._ensure_model_and_draft(
        ctx.db, sess=v.sess, graph=v.graph, prompt=v.prompt
    )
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
