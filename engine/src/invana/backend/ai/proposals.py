"""Assistant proposals: the changes one answer suggests, each a step a person accepts or rejects.

The tables and the shapes a person reads; ``propose`` (``propose.py``) checks and
saves the steps, and ``accept.py`` decides them::

    proposal = await get_proposal(ctx, proposal_id)   # the person's own; another's is not found
    answer_block = block(proposal)
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Enum, ForeignKey, UniqueConstraint, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.ai.sessions import Session
from invana.backend.core.db import Base, HasCreatedAt, HasId
from invana.backend.core.errors import NotFound
from invana.backend.ontology.models.base import Property
from invana.backend.ontology.models.store import (
    EdgeTypeIn,
    EdgeTypePatch,
    NodeTypeIn,
    NodeTypePatch,
)
from invana.backend.ontology.stitches import StitchIn

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class StepState(StrEnum):
    """Where a step is."""

    OPEN = "open"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    STALE = "stale"  # no longer fits what it was proposed against; nothing applied


class Proposal(HasId, HasCreatedAt, Base):
    """The changes one answer suggests."""

    __tablename__ = "assistant_proposals"

    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_sessions.id", ondelete="CASCADE"), index=True)
    turn_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_turns.id", ondelete="CASCADE"))
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"))
    summary: Mapped[str]  # one line


class ProposalStep(HasId, Base):
    """One change in a proposal."""

    __tablename__ = "assistant_steps"
    __table_args__ = (UniqueConstraint("proposal_id", "n"),)

    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_proposals.id", ondelete="CASCADE"))
    n: Mapped[int]  # order in its proposal
    kind: Mapped[str]  # node_type.add, property.add, stitch.declare, …
    target: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the model, type key or stitch ends it changes
    args: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # what it sets
    base: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # draft id, type keys, steps needed, issues
    state: Mapped[StepState] = mapped_column(_enum(StepState, "assistant_step_state"), default=StepState.OPEN)
    reason: Mapped[str | None]  # why stale or refused
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # what accepting made: a draft version, a stitch id
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None]


# ── shapes ──────────────────────────────────────────────────────────────────

StepKind = Literal[
    "node_type.add",
    "node_type.change",
    "node_type.remove",
    "edge_type.add",
    "edge_type.change",
    "edge_type.remove",
    "property.add",
    "property.change",
    "property.remove",
    "stitch.declare",
]
KIND_NAMES: tuple[str, ...] = StepKind.__args__  # type: ignore[attr-defined]

ARGS: dict[str, type[BaseModel]] = {
    "node_type.add": NodeTypeIn,
    "node_type.change": NodeTypePatch,
    "edge_type.add": EdgeTypeIn,
    "edge_type.change": EdgeTypePatch,
    "property.add": Property,
    "stitch.declare": StitchIn,
}


class StepIn(BaseModel):
    """One change as the LLM writes it: its kind, where by name, and what it sets."""

    model_config = ConfigDict(extra="forbid")

    kind: StepKind
    model: str | None = None  # every kind but stitch.declare
    type: str | None = None  # the node or edge type changed; for property.* the type that holds it
    property: str | None = None  # property.change and .remove
    args: dict[str, Any] = {}


class StepOut(BaseModel):
    """One step, as the person reads it."""

    n: int
    kind: str
    target: dict[str, Any]
    args: dict[str, Any]
    issues: list[str]  # found when proposed
    after: list[int]  # steps it needs accepted first
    state: StepState
    reason: str | None
    result: dict[str, Any] | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None


class ProposalOut(BaseModel):
    """A proposal and its steps, in order."""

    id: uuid.UUID
    session_id: uuid.UUID
    turn_id: uuid.UUID
    summary: str
    created_at: datetime
    steps: list[StepOut]


def _step_out(step: ProposalStep) -> StepOut:
    return StepOut(
        n=step.n,
        kind=step.kind,
        target=step.target,
        args=step.args,
        issues=step.base.get("issues", []),
        after=step.base.get("after", []),
        state=step.state,
        reason=step.reason,
        result=step.result,
        decided_by=step.decided_by,
        decided_at=step.decided_at,
    )


async def steps_of(session: AsyncSession, proposal: Proposal) -> list[ProposalStep]:
    query = select(ProposalStep).where(ProposalStep.proposal_id == proposal.id).order_by(ProposalStep.n)
    return list(await session.scalars(query))


async def proposal_out(session: AsyncSession, proposal: Proposal) -> ProposalOut:
    return ProposalOut(
        id=proposal.id,
        session_id=proposal.session_id,
        turn_id=proposal.turn_id,
        summary=proposal.summary,
        created_at=proposal.created_at,
        steps=[_step_out(s) for s in await steps_of(session, proposal)],
    )


async def own_proposal(session: AsyncSession, ctx: Context, proposal_id: uuid.UUID) -> Proposal:
    """The person's proposal in the Graph; another person's is not found."""
    proposal = await session.get(Proposal, proposal_id)
    owner = await session.scalar(select(Session.user_id).where(Session.id == proposal.session_id)) if proposal else None
    if proposal is None or proposal.graph_id != ctx.graph.id or owner != ctx.principal.user_id:
        raise NotFound(f"No proposal {proposal_id} in {ctx.graph.name}.")
    return proposal


async def get_proposal(ctx: Context, proposal_id: uuid.UUID) -> ProposalOut:
    """The person's proposal with its steps."""
    async with ctx.database.session() as session:
        return await proposal_out(session, await own_proposal(session, ctx, proposal_id))


def block(proposal: ProposalOut) -> dict[str, Any]:
    """The ``proposal`` block the person sees."""
    return {"kind": "proposal", **proposal.model_dump(mode="json", include={"id", "summary", "steps"})}
