"""Deciding: a person accepts or rejects the steps of a proposal.

Accepting a step checks it again and applies it as the person, through the function
that does it by hand; a draft is started when the model has none. A step that no
longer fits (the draft was published or discarded, a type is gone, the store refuses
it) turns ``stale`` and nothing is applied::

    out = await accept_step(ctx, proposal.id, 1)       # needs a modeller; stale → ProposalStale
    out = await reject_step(ctx, proposal.id, 2)
    out = await accept_all(ctx, proposal.id)           # in order; stops at the first stale step
"""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.record.recorder import AccessAction, add_governance_event
from invana.backend.ai.errors import ProposalStale
from invana.backend.ai.proposals import (
    ProposalOut,
    ProposalStep,
    StepState,
    get_proposal,
    own_proposal,
    proposal_out,
    steps_of,
)
from invana.backend.core.errors import Conflict, NotFound, ValidationFailed
from invana.backend.graphdata.run import Acting, guarded_graph
from invana.backend.ontology.actors import Caller, caller_of
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape, Property
from invana.backend.ontology.models.store import (
    EdgeTypeIn,
    EdgeTypePatch,
    NodeTypeIn,
    NodeTypePatch,
    add_edge_type,
    add_node_type,
    draft_version,
    remove_edge_type,
    remove_node_type,
    start_draft,
    update_edge_type,
    update_node_type,
    version_content,
)
from invana.backend.ontology.stitches import StitchIn, declare_stitch

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context


class _Stale(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _open_step(steps: list[ProposalStep], n: int) -> ProposalStep:
    step = next((s for s in steps if s.n == n), None)
    if step is None:
        raise NotFound(f"The proposal has no step {n}.")
    if step.state is not StepState.OPEN:
        raise Conflict(f"Step {n} is already {step.state.value}.")
    return step


def _located(content: Content, target: dict[str, Any]) -> NodeTypeShape | EdgeTypeShape:
    """The type a step changes in the draft: by key, or by name when this proposal added it."""
    types: list[Any] = content.node_types if target["on"] == "node" else content.edge_types
    key = target.get("type_key")
    found = next((t for t in types if (str(t.key) == key if key else t.name == target["type"])), None)
    if found is None:
        raise _Stale(f"The draft no longer has {target['type']}.")
    return found


def _properties(owner: NodeTypeShape | EdgeTypeShape, step: ProposalStep) -> list[Property]:
    name = step.target["property"]
    existing = next((p for p in owner.properties if p.name == name), None)
    if step.kind == "property.add":
        if existing is not None:
            raise _Stale(f"{owner.name} already has {name}.")
        return [*owner.properties, Property.model_validate(step.args)]
    if existing is None:
        raise _Stale(f"{owner.name} no longer has {name}.")
    if step.kind == "property.remove":
        return [p for p in owner.properties if p.name != name]
    changed = Property.model_validate(existing.model_dump() | step.args)
    return [changed if p.name == name else p for p in owner.properties]


async def _change(session: AsyncSession, model: Model, content: Content, step: ProposalStep, actor: Caller) -> None:
    """Apply one draft step through the function that does it by hand, as the person, naming the proposal."""
    kind, args = step.kind, step.args
    by = {"actor": actor, "proposal_id": step.proposal_id}
    if kind == "node_type.add":
        await add_node_type(session, model, NodeTypeIn.model_validate(args), **by)
        return
    if kind == "edge_type.add":
        await add_edge_type(session, model, EdgeTypeIn.model_validate(args), **by)
        return
    found = _located(content, step.target)
    if kind == "node_type.change":
        await update_node_type(session, model, found.key, NodeTypePatch.model_validate(args), **by)
    elif kind == "node_type.remove":
        await remove_node_type(session, model, found.key, **by)
    elif kind == "edge_type.change":
        await update_edge_type(session, model, found.key, EdgeTypePatch.model_validate(args), **by)
    elif kind == "edge_type.remove":
        await remove_edge_type(session, model, found.key, **by)
    elif isinstance(found, NodeTypeShape):
        await update_node_type(session, model, found.key, NodeTypePatch(properties=_properties(found, step)), **by)
    else:
        await update_edge_type(session, model, found.key, EdgeTypePatch(properties=_properties(found, step)), **by)


async def _apply(session: AsyncSession, ctx: Context, step: ProposalStep, steps: list[ProposalStep]) -> dict[str, Any]:
    """Check ``step`` again and apply it as the person; what it made, or ``_Stale``."""
    try:
        if step.kind == "stitch.declare":
            acting = Acting(session, ctx.pool, ctx.principal, ctx.settings, ctx.record)
            connector = await guarded_graph(acting, ctx.graph.id)
            data = StitchIn.model_validate(step.args)
            stitch = await declare_stitch(session, ctx.graph, connector, data, created_by=ctx.principal.user_id)
            return {"stitch": str(stitch.id)}
        model = await session.get(Model, uuid.UUID(step.target["model_id"]))
        if model is None:
            raise _Stale(f"The model {step.target['model']} is gone.")
        draft = await draft_version(session, model)
        base = step.base.get("draft")
        started = {s.result.get("started") for s in steps if s.result}  # drafts this proposal started
        if (base is not None and (draft is None or str(draft.id) != base)) or (
            base is None and draft is not None and str(draft.id) not in started
        ):
            raise _Stale(f"{model.name}'s draft changed since this was proposed: it was published or discarded.")
        new = None
        if draft is None:
            draft = await start_draft(session, model)
            new = str(draft.id)
        content = await version_content(session, draft)
        keys = {str(t.key) for t in [*content.node_types, *content.edge_types]}
        if not set(step.base.get("keys", [])) <= keys:
            raise _Stale(f"A type this step reads is gone from {model.name}'s draft.")
        await _change(session, model, content, step, caller_of(ctx.principal))
        return {"draft": draft.number, **({"started": new} if new else {})}
    except (ValidationFailed, Conflict, NotFound, ValidationError) as error:
        reason = error.detail if isinstance(error, ValidationFailed | Conflict | NotFound) else str(error)
        raise _Stale(reason) from None


async def _record(
    session: AsyncSession,
    ctx: Context,
    action: AccessAction,
    proposal_id: uuid.UUID,
    n: int,
    status: int,
    detail: dict[str, Any],
) -> None:
    """Write a decided step to the Graph's history, in the decision's own session; no request, no record."""
    if ctx.record is None:
        return
    await add_governance_event(
        session,
        action,
        ctx.record.context,
        graph_id=ctx.graph.id,
        user_id=ctx.principal.user_id,
        username=ctx.principal.username,
        via=ctx.principal.via,
        status=status,
        detail={"graph": ctx.graph.name, "proposal": str(proposal_id), "n": n, **detail},
    )


async def accept_step(ctx: Context, proposal_id: uuid.UUID, n: int) -> ProposalOut:
    """Accept step ``n`` as the person: checked again, then applied; a stale step is saved stale and refused.

    Either way the step is written to the access record as ``proposal_accepted``: with
    what it made, or with why it went stale (status 409).
    """
    decided: dict[str, Any] = {}
    try:
        async with ctx.database.session() as session:
            proposal = await own_proposal(session, ctx, proposal_id)
            steps = await steps_of(session, proposal)
            step = _open_step(steps, n)
            waiting = [s.n for s in steps if s.n in step.base.get("after", []) and s.state is StepState.OPEN]
            if waiting:
                raise ValidationFailed(f"Accept step {waiting[0]} first: step {n} needs it.")
            decided = {"kind": step.kind, "target": step.target}
            step.result = result = await _apply(session, ctx, step, steps)
            step.state, step.decided_by, step.decided_at = StepState.ACCEPTED, ctx.principal.user_id, datetime.now(UTC)
            out = await proposal_out(session, proposal)
            result_detail = decided | {"result": result}
            await _record(session, ctx, AccessAction.PROPOSAL_ACCEPTED, proposal_id, n, 200, result_detail)
        return out
    except _Stale as stale:
        async with ctx.database.session() as session:
            await session.execute(
                update(ProposalStep)
                .where(
                    ProposalStep.proposal_id == proposal_id, ProposalStep.n == n, ProposalStep.state == StepState.OPEN
                )
                .values(
                    state=StepState.STALE,
                    reason=stale.reason,
                    decided_by=ctx.principal.user_id,
                    decided_at=datetime.now(UTC),
                )
            )
            await _record(
                session, ctx, AccessAction.PROPOSAL_ACCEPTED, proposal_id, n, 409, decided | {"stale": stale.reason}
            )
        raise ProposalStale(f"Step {n} no longer fits: {stale.reason}") from None


async def reject_step(ctx: Context, proposal_id: uuid.UUID, n: int) -> ProposalOut:
    """Reject step ``n``; nothing changes but the step, written to the access record as ``proposal_rejected``."""
    async with ctx.database.session() as session:
        proposal = await own_proposal(session, ctx, proposal_id)
        step = _open_step(await steps_of(session, proposal), n)
        step.state, step.decided_by, step.decided_at = StepState.REJECTED, ctx.principal.user_id, datetime.now(UTC)
        decided = {"kind": step.kind, "target": step.target}
        out = await proposal_out(session, proposal)
        await _record(session, ctx, AccessAction.PROPOSAL_REJECTED, proposal_id, n, 200, decided)
    return out


async def accept_all(ctx: Context, proposal_id: uuid.UUID) -> ProposalOut:
    """Accept every open step in order, each on its own; stops at the first that is stale or refused."""
    async with ctx.database.session() as session:
        proposal = await own_proposal(session, ctx, proposal_id)
        open_steps = [s.n for s in await steps_of(session, proposal) if s.state is StepState.OPEN]
    for n in open_steps:
        await accept_step(ctx, proposal_id, n)
    return await get_proposal(ctx, proposal_id)
