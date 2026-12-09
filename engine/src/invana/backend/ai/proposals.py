"""Assistant proposals: the changes one answer suggests, each a step a person accepts or rejects.

The tables, the shapes a person reads, and what a proposal kind's check and accept work with; ``propose``
(``propose.py``) checks and saves the steps, ``accept.py`` decides them, and each kind (``registry.KINDS``) holds its
own check and accept::

    proposal = await get_proposal(ctx, proposal_id)   # the person's own; another's is not found
    answer_block = block(proposal)
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import Enum, ForeignKey, UniqueConstraint, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal
from invana.backend.ai.sessions import Session
from invana.backend.core.db import Base, HasCreatedAt, HasId
from invana.backend.core.errors import InvanaError, NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context
    from invana.backend.connectors.guard import CallRecord
    from invana.backend.connectors.pool import ConnectorPool
    from invana.backend.core.config import Settings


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
    turn_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assistant_turns.id", ondelete="CASCADE")
    )  # the answer that proposed it; null: written by Invana from a refusal (a hidden model's Fix)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE")
    )  # the Graph its model steps change; null for policy and agent steps
    summary: Mapped[str]  # one line


class ProposalStep(HasId, Base):
    """One change in a proposal."""

    __tablename__ = "assistant_steps"
    __table_args__ = (UniqueConstraint("proposal_id", "n"),)

    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_proposals.id", ondelete="CASCADE"))
    n: Mapped[int]  # order in its proposal
    kind: Mapped[str]  # node_type.add, property.add, stitch.declare, policy.change, agent.create, …
    target: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the model and type, stitch ends, policy or agent it changes
    args: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # what it sets
    base: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict
    )  # issues, steps needed, and what it read: draft id and type keys, a policy's version, an agent's updated_at
    state: Mapped[StepState] = mapped_column(_enum(StepState, "assistant_step_state"), default=StepState.OPEN)
    reason: Mapped[str | None]  # why stale or refused
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # what accepting made: a draft version, a stitch id
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None]


# ── shapes ──────────────────────────────────────────────────────────────────


class StepIn(BaseModel):
    """One change as the LLM writes it: its kind, where by name, and what it sets."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    model: str | None = None  # a model step's model
    type: str | None = None  # the node or edge type changed; for property.* the type that holds it
    property: str | None = None  # property.change and .remove
    policy: str | None = None  # policy.change, .attach and .detach
    agent: str | None = None  # policy.attach and .detach, agent.change
    connection: str | None = None  # cap.attach
    args: dict[str, Any] = {}


@dataclass
class Written:
    """A step as the LLM wrote it, ``i``-th, with its ``args`` read as its kind reads them."""

    i: int
    step: StepIn
    args: BaseModel | None


@dataclass
class Planned:
    """A step as its kind's check found it: what it changes, what it sets, what it read, why it may not fit, and the
    steps of the same proposal it needs accepted first."""

    kind: str
    target: dict[str, Any]
    args: dict[str, Any]
    base: dict[str, Any] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    after: set[int] = field(default_factory=set)


@dataclass
class Proposing:
    """What a proposal is checked in: the person's database session, the person, the Graph (none for a proposal with
    no model step) and the proposing agent, which no step may target; the pool, settings and record a check that
    reads a connection reaches it through (a load's preview); each kind's check adds its steps to ``planned``, a
    step's number being its place there."""

    session: AsyncSession
    principal: Principal
    graph: Graph | None
    agent_id: uuid.UUID | None
    planned: list[Planned] = field(default_factory=list)
    pool: ConnectorPool | None = None
    settings: Settings | None = None
    record: CallRecord | None = None


class Stale(Exception):
    """A step no longer fits what it was proposed against, so accepting it applies nothing."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class StaysOpen(Exception):
    """The function that does a step by hand refused it for a reason the person can fix (a draft that would not
    publish): nothing is applied, the step stays open to accept again, and ``error`` is what the person is told."""

    def __init__(self, error: InvanaError) -> None:
        super().__init__(error.detail)
        self.error = error


def step_refused(i: int, error: ValidationError) -> ValidationFailed:
    """A step whose ``args`` do not fit, as the LLM reads it: the whole ``propose`` is refused, to be written again."""
    first = error.errors()[0]
    where = ".".join(str(p) for p in first["loc"])
    return ValidationFailed(f"Step {i}: {where} {first['msg']}.")


class StepOut(BaseModel):
    """One step, as the person reads it."""

    n: int
    kind: str
    target: dict[str, Any]
    args: dict[str, Any]
    issues: list[str]  # found when proposed
    after: list[int]  # steps it needs accepted first
    preview: dict[str, Any] | None  # what a load step would write: rows, created, updated, unchanged, refused
    state: StepState
    reason: str | None
    result: dict[str, Any] | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None


class ProposalOut(BaseModel):
    """A proposal and its steps, in order."""

    id: uuid.UUID
    session_id: uuid.UUID
    turn_id: uuid.UUID | None  # null for one written by Invana
    author: Literal["agent", "invana"]  # invana: made by the engine from a refusal, never by an LLM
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
        preview=step.base.get("preview"),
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
        author="agent" if proposal.turn_id else "invana",
        summary=proposal.summary,
        created_at=proposal.created_at,
        steps=[_step_out(s) for s in await steps_of(session, proposal)],
    )


async def own_proposal(session: AsyncSession, ctx: Context, proposal_id: uuid.UUID) -> Proposal:
    """The person's proposal; another person's is not found."""
    proposal = await session.get(Proposal, proposal_id)
    owner = await session.scalar(select(Session.user_id).where(Session.id == proposal.session_id)) if proposal else None
    if proposal is None or owner != ctx.principal.user_id:
        raise NotFound(f"No proposal {proposal_id}.")
    return proposal


async def get_proposal(ctx: Context, proposal_id: uuid.UUID) -> ProposalOut:
    """The person's proposal with its steps."""
    async with ctx.database.session() as session:
        return await proposal_out(session, await own_proposal(session, ctx, proposal_id))


def block(proposal: ProposalOut) -> dict[str, Any]:
    """The ``proposal`` block the person sees."""
    return {"kind": "proposal", **proposal.model_dump(mode="json", include={"id", "summary", "steps"})}
