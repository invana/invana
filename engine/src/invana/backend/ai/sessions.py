"""Assistant sessions: one person's conversation with the assistant in one Graph, and its turns.

A session belongs to its person and reads in the Graph's default World; its LLM is
the one picked when it started (a connection and an LLM in use on it). Each turn is
one question and its answer: the context chips as they were, the answer's blocks,
the tool calls the runtime made, and the engine's token counts and timing::

    session = Session(user_id=user.id, graph_id=graph.id, connection_id=connection.id, llm="qwen2.5:0.5b",
                      title="Which airports have no country?")
    turn = Turn(session_id=session.id, n=1, question="Which airports have no country?")

Starting one checks its LLM first: an LLM provider's LLM that is in use, that the
person's role may use, and that takes tools; none named, the ``assistant`` default.
``list_assistant_llms`` lists what may be picked, by the same check::

    choices = await list_assistant_llms(session, pool, principal)               # [AssistantLlm(llm=…, tools=True)]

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
from sqlalchemy import Enum, ForeignKey, UniqueConstraint, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal
from invana.backend.ai.errors import AssistantLlmNoTools, AssistantNoLlm
from invana.backend.connectors.connections import Connection, get_connection, list_connections
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.access import Job, in_use, list_defaults
from invana.backend.connectors.sources.llm.base import Llm, LlmProvider
from invana.backend.core.db import Base, HasCreatedAt, HasId, HasTimestamps
from invana.backend.core.errors import InvanaError, NotFound, PermissionDenied, ValidationFailed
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


class ConnectionReport(BaseModel):
    """What a run did through one connection."""

    name: str
    calls: int
    rows: int
    failed: int


class SentReport(BaseModel):
    """What left for the LLM, by the tool that read it: ``count`` calls, ``chars`` characters."""

    label: str
    count: int
    chars: int


class RunReport(BaseModel):
    """A turn in counters, written by the engine from what the turn kept; the Studio only words it."""

    calls: int
    reads: int
    writes: int
    failed: int
    approved: int  # proposed steps the person accepted
    rows: int
    tokens: dict[str, int]  # in, out
    connections: list[ConnectionReport]
    sent: list[SentReport]


def run_report(turn: Turn, approved: int, llm_connection: str | None) -> RunReport:
    """The report of a turn: its tool calls counted, and per connection the LLM's and the Graph's database."""
    calls = turn.tools
    failed = [c for c in calls if c.get("outcome") != "ok"]
    writes = [c for c in calls if c.get("writes")]
    by: dict[str, list[dict[str, Any]]] = {}
    for c in calls:
        if c.get("connection"):
            by.setdefault(str(c["connection"]), []).append(c)
    connections = [
        ConnectionReport(
            name=name,
            calls=len(cs),
            rows=sum(int(c.get("rows", 0)) for c in cs),
            failed=sum(c.get("outcome") != "ok" for c in cs),
        )
        for name, cs in by.items()
    ]
    rounds = len({c.get("round") for c in calls}) + (1 if turn.state is TurnState.ANSWERED else 0)
    if llm_connection and rounds:
        connections.insert(0, ConnectionReport(name=llm_connection, calls=rounds, rows=0, failed=0))
    sent: dict[str, SentReport] = {}
    for c in calls:
        row = sent.setdefault(str(c["name"]), SentReport(label=str(c["name"]), count=0, chars=0))
        row.count += 1
        row.chars += int(c.get("llm_chars", 0))
    return RunReport(
        calls=len(calls),
        reads=len(calls) - len(writes),
        writes=len(writes),
        failed=len(failed),
        approved=approved,
        rows=sum(int(c.get("rows", 0)) for c in calls),
        tokens={"in": turn.tokens_in, "out": turn.tokens_out},
        connections=connections,
        sent=list(sent.values()),
    )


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
    report: RunReport | None = None  # the turn in counters; none while it runs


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


class AssistantLlm(BaseModel):
    """An LLM the person may pick for a session: in use and allowed for their role; one without tools cannot run."""

    connection_id: uuid.UUID
    connection: str  # the LLM provider's name
    llm: str
    title: str
    tools: bool  # false: listed, but a session refuses it with assistant.llm_no_tools
    default: bool  # the assistant default


async def _provider(
    pool: ConnectorPool, connection: Connection, principal: Principal, record: CallRecord | None
) -> Guarded:
    guarded = await pool.guarded(connection, principal, record)
    if not isinstance(guarded.connector, LlmProvider):
        raise ValidationFailed(f"{connection.name!r} is not an LLM provider.")
    return guarded


def _check(connection: Connection, guarded: Guarded, offered: list[Llm], llm: str) -> Llm:
    """``llm`` as its provider offers it, if a session may think with it: in use, the role's, and taking tools."""
    if not in_use(connection, llm):
        raise AssistantNoLlm(f"{llm} is not in use on {connection.name!r}; an admin switches it on.")
    guarded.access.require_llm(llm)  # the role may use it
    found = next((o for o in offered if o.id == llm), None)
    if found is None:
        raise AssistantNoLlm(f"{connection.name!r} no longer offers {llm}.")
    if not found.tools:
        raise AssistantLlmNoTools(f"{llm} takes no tools, so it cannot read the Graph; pick one that does.")
    return found


async def list_assistant_llms(
    session: AsyncSession, pool: ConnectorPool, principal: Principal, record: CallRecord | None = None
) -> list[AssistantLlm]:
    """The LLMs in use that the person's role may use, by provider; each says whether it takes tools.

    The same check as starting a session, so an LLM listed with ``tools`` starts one. A
    provider that cannot list its LLMs right now is left out.
    """
    default = (await list_defaults(session))[Job.ASSISTANT]
    picked = (default[0].id, default[1]) if default else None
    found: list[AssistantLlm] = []
    for connection in await list_connections(session):
        switched_on = sorted(llm for llm in (connection.llm_access or {}) if in_use(connection, llm))
        if not switched_on:
            continue
        try:
            guarded = await _provider(pool, connection, principal, record)
            offered = await guarded.llms()
        except InvanaError:
            continue
        for llm in switched_on:
            try:
                ok = _check(connection, guarded, offered, llm)
            except AssistantLlmNoTools:
                ok = next(o for o in offered if o.id == llm)
            except AssistantNoLlm, PermissionDenied:
                continue
            found.append(
                AssistantLlm(
                    connection_id=connection.id,
                    connection=connection.name,
                    llm=llm,
                    title=ok.title,
                    tools=ok.tools,
                    default=picked == (connection.id, llm),
                )
            )
    return found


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
    guarded = await _provider(pool, connection, principal, record)
    _check(connection, guarded, await guarded.llms(), llm)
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
    from invana.backend.ai.proposals import (  # noqa: PLC0415 - proposals import this module
        Proposal,
        ProposalStep,
        StepState,
    )

    row = await own_session(session, graph, principal, session_id)
    out = await _out(session, row)
    turns = list(await session.scalars(select(Turn).where(Turn.session_id == row.id).order_by(Turn.n)))
    accepted = dict(
        (
            await session.execute(
                select(Proposal.turn_id, func.count())
                .join(ProposalStep, ProposalStep.proposal_id == Proposal.id)
                .where(Proposal.session_id == row.id, ProposalStep.state == StepState.ACCEPTED)
                .group_by(Proposal.turn_id)
            )
        ).all()
    )
    shown = []
    for t in turns:
        turn = TurnOut.model_validate(t, from_attributes=True)
        if t.state is not TurnState.RUNNING:
            turn.report = run_report(t, accepted.get(t.id, 0), out.connection)
        shown.append(turn)
    return SessionDetail(**out.model_dump(), turns=shown)


async def delete_session(session: AsyncSession, graph: Graph, principal: Principal, session_id: uuid.UUID) -> None:
    """Delete the person's session, its turns and its proposals."""
    await session.delete(await own_session(session, graph, principal, session_id))
