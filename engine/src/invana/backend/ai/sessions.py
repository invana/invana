"""Assistant sessions: one person's conversation with the assistant in one Graph, and its turns.

A session belongs to its person and reads in the Graph's default World; its LLM is
the one picked when it started (a connection and an LLM in use on it). Each turn is
one question and its answer: the context chips as they were, the answer's blocks,
the tool calls the runtime made, and the engine's token counts and timing::

    session = Session(user_id=user.id, graph_id=graph.id, connection_id=connection.id, llm="qwen2.5:0.5b",
                      title="Which airports have no country?")
    turn = Turn(session_id=session.id, n=1, question="Which airports have no country?")

Starting, listing, reading and deleting sessions, and asking, come with the runtime.
"""

import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import Enum, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, HasCreatedAt, HasId, HasTimestamps


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class TurnState(StrEnum):
    """Where a turn is."""

    RUNNING = "running"
    ANSWERED = "answered"
    STOPPED = "stopped"  # the person stopped it; what was read is kept
    FAILED = "failed"


class Session(HasId, HasTimestamps, Base):
    """One person's conversation with the assistant in one Graph."""

    __tablename__ = "assistant_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("connections.id", ondelete="SET NULL")
    )  # the LLM's provider; null once it is deleted
    llm: Mapped[str]  # the LLM picked, as its provider names it
    title: Mapped[str]  # the first question, shortened


class Turn(HasId, HasCreatedAt, Base):
    """One question and its answer."""

    __tablename__ = "assistant_turns"
    __table_args__ = (UniqueConstraint("session_id", "n"),)

    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_sessions.id", ondelete="CASCADE"))
    n: Mapped[int]  # 1, 2, … in its session
    question: Mapped[str]
    context: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)  # chips: {kind, ref, label}
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)  # the answer
    tools: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list
    )  # each call: name, arguments, outcome, took_ms
    state: Mapped[TurnState] = mapped_column(_enum(TurnState, "assistant_turn_state"), default=TurnState.RUNNING)
    tokens_in: Mapped[int] = mapped_column(default=0)
    tokens_out: Mapped[int] = mapped_column(default=0)
    took_ms: Mapped[float] = mapped_column(default=0.0)
