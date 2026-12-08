"""Deciding: a person accepts or rejects the steps of a proposal.

Accepting a step checks it again and applies it as the person, through its kind's accept function, which calls the
function that does it by hand. A step that no longer fits (a model's draft was published or discarded, a type is gone,
a policy's version or an agent's ``updated_at`` moved, the hand-made function refuses it) turns ``stale`` and nothing
is applied; one that needs a fresh sign-in, or that the hand-made function refuses for a reason the person can fix
(``StaysOpen``: a draft that would not publish), is refused and stays open, to accept again::

    out = await accept_step(ctx, proposal.id, 1)       # stale → ProposalStale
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
    Stale,
    StaysOpen,
    StepState,
    get_proposal,
    own_proposal,
    proposal_out,
    steps_of,
)
from invana.backend.ai.tools.registry import KINDS
from invana.backend.core.errors import Conflict, NotFound, ValidationFailed

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context


def _open_step(steps: list[ProposalStep], n: int) -> ProposalStep:
    step = next((s for s in steps if s.n == n), None)
    if step is None:
        raise NotFound(f"The proposal has no step {n}.")
    if step.state is not StepState.OPEN:
        raise Conflict(f"Step {n} is already {step.state.value}.")
    return step


async def _apply(session: AsyncSession, ctx: Context, step: ProposalStep, steps: list[ProposalStep]) -> dict[str, Any]:
    """Check ``step`` again and apply it as the person, by its kind; what it made, or ``Stale``."""
    found = KINDS.get(step.kind)
    if found is None:
        raise Stale(f"{step.kind} is not a kind any more.")
    try:
        return await found.accept(session, ctx, step, steps)
    except (ValidationFailed, Conflict, NotFound, ValidationError) as error:
        reason = error.detail if isinstance(error, ValidationFailed | Conflict | NotFound) else str(error)
        raise Stale(reason) from None


async def _record(
    session: AsyncSession,
    ctx: Context,
    action: AccessAction,
    proposal_id: uuid.UUID,
    n: int,
    status: int,
    detail: dict[str, Any],
) -> None:
    """Write a decided step to the access record, and to its Graph's history when it has one, in the decision's own
    session; no request, no record."""
    if ctx.record is None:
        return
    graph = {"graph": ctx.graph.name} if ctx.graph else {}
    await add_governance_event(
        session,
        action,
        ctx.record.context,
        graph_id=ctx.graph.id if ctx.graph else None,
        user_id=ctx.principal.user_id,
        username=ctx.principal.username,
        via=ctx.principal.via,
        status=status,
        detail=graph | {"proposal": str(proposal_id), "n": n, **detail},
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
    except Stale as stale:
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
    except StaysOpen as kept:  # nothing applied; the step stays open, to accept once its cause is fixed
        async with ctx.database.session() as session:
            refused = decided | {"refused": kept.error.code, "detail": kept.error.detail}
            await _record(session, ctx, AccessAction.PROPOSAL_ACCEPTED, proposal_id, n, kept.error.status, refused)
        raise kept.error from None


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
