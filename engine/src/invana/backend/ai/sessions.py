"""Assistant sessions: one person's conversation with the assistant in one Graph, and its turns.

A session belongs to its person and reads in the Graph's default World; its LLM is
the one picked when it started (a connection and an LLM in use on it). Each turn is
one question and its answer: the context chips as they were, the answer's blocks,
the tool calls the runtime made, and the engine's token counts and timing::

    session = Session(user_id=user.id, graph_id=graph.id, connection_id=connection.id, llm="qwen2.5:0.5b",
                      title="Which airports have no country?")
    turn = Turn(session_id=session.id, n=1, question="Which airports have no country?")

Starting one checks its LLM first: an LLM provider's LLM that is in use, that the
person's role may use, and that takes tools; none named, the ``assistant`` default::

    started = await start_session(session, pool, principal, graph)              # the assistant default
    mine = await list_sessions(session, graph, principal)                        # newest first
    detail = await get_session(session, graph, principal, started.id)            # with its turns

A session is its person's: another person's reads as not found. Asking is ``runtime.ask``.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel
from sqlalchemy import Enum, ForeignKey, UniqueConstraint, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal
from invana.backend.ai.errors import AssistantLlmNoTools, AssistantNoLlm
from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.connectors.guard import CallRecord
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.access import Job, in_use, list_defaults
from invana.backend.connectors.sources.llm.base import LlmProvider
from invana.backend.core.db import Base, HasCreatedAt, HasId, HasTimestamps
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph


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


class TurnOut(BaseModel):
    """One question and its answer, as the person reads it."""

    n: int
    question: str
    context: list[dict[str, Any]]
    blocks: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    state: TurnState
    tokens_in: int
    tokens_out: int
    took_ms: float
    created_at: datetime


class SessionOut(BaseModel):
    """A session, as its person lists it."""

    id: uuid.UUID
    connection_id: uuid.UUID | None
    connection: str | None  # the LLM provider's name; null once it is deleted
    llm: str
    title: str
    created_at: datetime
    updated_at: datetime


class SessionDetail(SessionOut):
    """A session with its turns, oldest first."""

    turns: list[TurnOut]


async def _out(session: AsyncSession, row: Session) -> SessionOut:
    connection = await session.get(Connection, row.connection_id) if row.connection_id else None
    return SessionOut(
        id=row.id,
        connection_id=row.connection_id,
        connection=connection.name if connection else None,
        llm=row.llm,
        title=row.title,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def assistant_llm(
    session: AsyncSession,
    pool: ConnectorPool,
    principal: Principal,
    connection_id: uuid.UUID | None,
    llm: str | None,
    record: CallRecord | None = None,
) -> tuple[Connection, str]:
    """The LLM a session thinks with: the one named, else the ``assistant`` default, checked for use and tools."""
    if connection_id is None or llm is None:
        default = (await list_defaults(session))[Job.ASSISTANT]
        if default is None:
            raise AssistantNoLlm("No LLM is picked and there is no assistant default; an admin sets one in Settings.")
        connection, llm = default
    else:
        connection = await get_connection(session, connection_id)
    if not in_use(connection, llm):
        raise AssistantNoLlm(f"{llm} is not in use on {connection.name!r}; an admin switches it on.")
    guarded = await pool.guarded(connection, principal, record)
    if not isinstance(guarded.connector, LlmProvider):
        raise ValidationFailed(f"{connection.name!r} is not an LLM provider.")
    guarded.access.require_llm(llm)  # the role may use it
    offered = next((o for o in await guarded.llms() if o.id == llm), None)
    if offered is None:
        raise AssistantNoLlm(f"{connection.name!r} no longer offers {llm}.")
    if not offered.tools:
        raise AssistantLlmNoTools(f"{llm} takes no tools, so it cannot read the Graph; pick one that does.")
    return connection, llm


async def start_session(
    session: AsyncSession,
    pool: ConnectorPool,
    principal: Principal,
    graph: Graph,
    connection_id: uuid.UUID | None = None,
    llm: str | None = None,
    record: CallRecord | None = None,
) -> SessionOut:
    """Start a session in ``graph`` with a checked LLM; its title is its first question."""
    connection, picked = await assistant_llm(session, pool, principal, connection_id, llm, record)
    row = Session(user_id=principal.user_id, graph_id=graph.id, connection_id=connection.id, llm=picked, title="")
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return await _out(session, row)


async def list_sessions(session: AsyncSession, graph: Graph, principal: Principal) -> list[SessionOut]:
    """The person's sessions in ``graph``, newest first."""
    rows = await session.scalars(
        select(Session)
        .where(Session.graph_id == graph.id, Session.user_id == principal.user_id)
        .order_by(Session.updated_at.desc())
    )
    return [await _out(session, r) for r in rows]


async def own_session(session: AsyncSession, graph: Graph, principal: Principal, session_id: uuid.UUID) -> Session:
    """The person's session ``session_id`` in ``graph``; another person's is not found."""
    row = await session.get(Session, session_id)
    if row is None or row.graph_id != graph.id or row.user_id != principal.user_id:
        raise NotFound(f"No session {session_id} in {graph.name}.")
    return row


async def get_session(
    session: AsyncSession, graph: Graph, principal: Principal, session_id: uuid.UUID
) -> SessionDetail:
    """The person's session with its turns."""
    row = await own_session(session, graph, principal, session_id)
    turns = await session.scalars(select(Turn).where(Turn.session_id == row.id).order_by(Turn.n))
    return SessionDetail(
        **(await _out(session, row)).model_dump(),
        turns=[TurnOut.model_validate(t, from_attributes=True) for t in turns],
    )


async def delete_session(session: AsyncSession, graph: Graph, principal: Principal, session_id: uuid.UUID) -> None:
    """Delete the person's session, its turns and its proposals."""
    await session.delete(await own_session(session, graph, principal, session_id))
