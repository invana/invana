"""Assistant proposals: the changes one answer suggests, each a step a person accepts or rejects.

A proposal belongs to the turn that made it. Each step names what it changes
(``target``), what it sets (``args``) and what it was proposed against (``base``: the
draft's version and type keys), so accepting it can check it again first; a step
that no longer fits turns ``stale`` and nothing is applied::

    proposal = Proposal(session_id=session.id, turn_id=turn.id, graph_id=graph.id, summary="Add iata to airport")
    step = ProposalStep(proposal_id=proposal.id, n=1, kind="property.add",
                        target={"model": "AirRoutes", "type_key": str(airport.key)},
                        args={"name": "iata", "range": "string"}, base={"draft": 2})

Proposing, accepting and rejecting come with the runtime.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Enum, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, HasCreatedAt, HasId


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
    base: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # what it was proposed against
    state: Mapped[StepState] = mapped_column(_enum(StepState, "assistant_step_state"), default=StepState.OPEN)
    reason: Mapped[str | None]  # why stale or refused
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # what accepting made: a draft version, a stitch id
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None]
