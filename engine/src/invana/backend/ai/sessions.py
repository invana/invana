"""Assistant sessions: one person's conversation with one of their agents, in one Graph or none, and its turns.

A session belongs to its person and reads in its Graph's default World (Explore's and Model's are on a Graph;
Access's and Agents' are on none); it is run by one of the person's agents, and its LLM is that agent's when it
started (a connection and an LLM in use on it). ``source`` says how it started: a conversation, **Run it** or an MCP
client. Each turn is
one question and its answer: the context chips as they were, the answer's blocks,
the tool calls the runtime made, and the engine's token counts and timing::

    session = Session(user_id=user.id, graph_id=graph.id, connection_id=connection.id, llm="qwen2.5:0.5b",
                      title="Which airports have no country?")
    turn = Turn(session_id=session.id, n=1, question="Which airports have no country?")

Starting one checks the agent's LLM first: an LLM provider's LLM that is in use, that
the person's role may use, and that takes tools; an agent with none uses the
``assistant`` default. ``list_assistant_llms`` lists what an agent may run on, by the
same check::

    choices = await list_assistant_llms(session, pool, principal)               # [AssistantLlm(llm=…, tools=True)]

    started = await start_session(session, pool, principal, agent.id, graph)    # on the agent's LLM
    mine = await list_all_sessions(session, principal, agent_id=agent.id)        # newest first
    detail = await get_session(session, principal, started.id)                   # with its turns

A session is its person's: another person's reads as not found. Asking is ``runtime.ask``.
"""

import uuid
from contextlib import suppress
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import (
    ColumnElement,
    Enum,
    ForeignKey,
    LargeBinary,
    UniqueConstraint,
    and_,
    delete,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, aliased, mapped_column

from invana.backend.access.identity.models import Principal
from invana.backend.ai.errors import AssistantLlmNoTools, AssistantNoLlm
from invana.backend.boards.models import Board
from invana.backend.connectors.connections import Connection, get_connection, list_connections
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.access import Job, in_use, list_defaults
from invana.backend.connectors.sources.llm.base import Llm, LlmProvider
from invana.backend.core.db import Base, HasCreatedAt, HasId, HasTimestamps, utcnow
from invana.backend.core.errors import InvanaError, NotFound, PermissionDenied, ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.store import actives
from invana.backend.policies.compiled import attached, compile_reach, graph_view, load_policy
from invana.backend.policies.models import RunStep, StandIn, StepText


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class TurnState(StrEnum):
    """Where a turn is."""

    RUNNING = "running"
    WAITING = "waiting"  # a tool call waits for its person to approve or deny it
    ANSWERED = "answered"
    STOPPED = "stopped"  # the person stopped it; what was read is kept
    FAILED = "failed"


class TurnLimit(StrEnum):
    """The limit a turn ended at, so its answer may be incomplete."""

    STEPS = "steps"  # max_steps: the LLM still asked for tools
    TOKENS = "tokens"  # an agent's max_run_tokens were spent


class Source(StrEnum):
    """How a session started."""

    CONVERSATION = "conversation"  # a question in the assistant's panel
    RUN_IT = "run_it"  # an agent's Run it
    MCP = "mcp"  # an outside client over MCP


class Session(HasId, HasTimestamps, Base):
    """One person's conversation with one of their agents, in one Graph or none."""

    __tablename__ = "assistant_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("graphs.id", ondelete="CASCADE"), index=True
    )  # null for a session on no Graph (Access, Agents)
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("connections.id", ondelete="SET NULL")
    )  # the LLM's provider; null once it is deleted
    llm: Mapped[str]  # the LLM picked, as its provider names it
    title: Mapped[str]  # the first question, shortened
    forked_from: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assistant_sessions.id", ondelete="RESTRICT"), index=True
    )  # the session it carries on from; null when not a fork
    forked_at_turn: Mapped[int | None]  # the last of the parent's turns it reads
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), index=True
    )  # the agent it is a run of; null once the agent is deleted
    source: Mapped[Source] = mapped_column(
        _enum(Source, "assistant_session_source"), default=Source.CONVERSATION, server_default=Source.CONVERSATION
    )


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
    )  # each call: name, arguments, outcome, took_ms, started_ms (since the conversation's first turn began)
    rounds: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list
    )  # each LLM converse: round, started_ms, took_ms, tokens_in, tokens_out, tool_calls
    state: Mapped[TurnState] = mapped_column(_enum(TurnState, "assistant_turn_state"), default=TurnState.RUNNING)
    tokens_in: Mapped[int] = mapped_column(default=0)
    tokens_out: Mapped[int] = mapped_column(default=0)
    took_ms: Mapped[float] = mapped_column(default=0.0)
    limit: Mapped[TurnLimit | None] = mapped_column(_enum(TurnLimit, "assistant_turn_limit"))  # null: answered freely
    limit_at: Mapped[int | None]  # the limit's value in effect then
    resume: Mapped[bytes | None] = mapped_column(
        LargeBinary
    )  # encrypted: what the LLM was sent and the turn's counters while it waits; cleared when it settles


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

    session_id: uuid.UUID  # the session it belongs to: a fork's parent for a turn it reads from there
    n: int
    question: str
    context: list[dict[str, Any]]
    blocks: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    rounds: list[dict[str, Any]] = []
    state: TurnState
    tokens_in: int
    tokens_out: int
    took_ms: float
    limit: TurnLimit | None = None
    limit_at: int | None = None
    created_at: datetime
    report: RunReport | None = None  # the turn in counters; none while it runs
    approval_ms: float = (
        0.0  # of the gap before this turn: how long the person took to decide on the last answer's steps
    )
    idle_ms: float = 0.0  # of the gap before this turn: the rest, when nothing was happening


class SessionOut(BaseModel):
    """A session, as its person lists it."""

    id: uuid.UUID
    agent_id: uuid.UUID | None  # the agent it runs as; null once it is deleted
    graph: str | None  # its Graph's name; null for a session on none
    connection_id: uuid.UUID | None
    connection: str | None  # the LLM provider's name; null once it is deleted
    llm: str
    title: str
    board: uuid.UUID | None  # the board whose conversation it is; null when none
    forked_from: uuid.UUID | None  # the session it carries on from; null when not a fork
    forked_at_turn: int | None  # the last of the parent's turns it reads
    created_at: datetime
    updated_at: datetime


class HiddenFromLlm(BaseModel):
    """A model or type the person sees that the session's agent's job or its LLM's cap keeps from the LLM."""

    model: str
    type: str | None = None  # the type, when only it is hidden
    side: Literal["job", "cap"]  # job: the agent's policy; cap: the LLM connection's
    policy: str | None  # the policy's name; null when the agent has no job
    policy_id: uuid.UUID | None = None
    connection: str | None = None  # the LLM connection the cap is on; side cap only


class LlmThatReaches(BaseModel):
    """One of the person's in-use LLMs whose cap covers every model the session's LLM's cap hides."""

    connection_id: uuid.UUID
    connection: str
    llm: str


class Hidden(BaseModel):
    """What the session's agent's job or its LLM's cap keeps from the LLM, and what would change it."""

    items: list[HiddenFromLlm] = []
    every: bool = False  # every model of the Graph is hidden
    llms: list[LlmThatReaches] = []  # LLMs whose cap covers every model hidden by the cap; none when no cap hides


class SessionDetail(SessionOut):
    """A session with its turns, oldest first."""

    turns: list[TurnOut]
    hidden: Hidden = Hidden()  # the Graph's models its agent's job or its LLM's cap keeps from the LLM
    approving_ms: float | None = (
        None  # how long the last answer's open steps have waited for a decision; null when none are open
    )


async def _out(session: AsyncSession, row: Session) -> SessionOut:
    connection = await session.get(Connection, row.connection_id) if row.connection_id else None
    graph = await session.get(Graph, row.graph_id) if row.graph_id else None
    return SessionOut(
        id=row.id,
        agent_id=row.agent_id,
        graph=graph.name if graph else None,
        connection_id=row.connection_id,
        connection=connection.name if connection else None,
        llm=row.llm,
        title=row.title,
        board=await session.scalar(select(Board.id).where(Board.session_id == row.id)),
        forked_from=row.forked_from,
        forked_at_turn=row.forked_at_turn,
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
        raise AssistantNoLlm(f"{llm} is not in use on {connection.name!r}; switch it on first.")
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
    default = (await list_defaults(session, principal.user_id))[Job.ASSISTANT]
    picked = (default[0].id, default[1]) if default else None
    found: list[AssistantLlm] = []
    for connection in await list_connections(session, principal.user_id):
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
        default = (await list_defaults(session, principal.user_id))[Job.ASSISTANT]
        if default is None:
            raise AssistantNoLlm("No LLM is picked and there is no assistant default; set one in Settings, Assistant.")
        connection, llm = default
    else:
        connection = await get_connection(session, connection_id, principal.user_id)
    if not in_use(connection, llm):
        raise AssistantNoLlm(f"{llm} is not in use on {connection.name!r}; switch it on first.")
    guarded = await _provider(pool, connection, principal, record)
    _check(connection, guarded, await guarded.llms(), llm)
    return connection, llm


async def start_session(
    session: AsyncSession,
    pool: ConnectorPool,
    principal: Principal,
    agent_id: uuid.UUID,
    graph: Graph | None,
    record: CallRecord | None = None,
) -> SessionOut:
    """Start a session run by one of the person's agents, on that agent's LLM, checked; an agent with no LLM of its
    own thinks with the ``assistant`` default. Explore and Model work in ``graph``, Access and Agents on none; the
    person's own agent in either. Its title is its first question."""
    from invana.backend.ai.agents import Agent  # noqa: PLC0415 — agents reads sessions
    from invana.backend.ai.tools.registry import BUILTINS  # noqa: PLC0415 — the tools read sessions

    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise NotFound("No such agent.")
    built = BUILTINS.get(agent.builtin_key or "")
    if built is not None and built.graph != (graph is not None):
        where = "in a Graph: name one" if built.graph else "on no Graph: leave graph out"
        raise ValidationFailed(f"{agent.name} works {where}.")
    connection, picked = await assistant_llm(session, pool, principal, agent.connection_id, agent.llm, record)
    row = Session(
        user_id=principal.user_id,
        graph_id=graph.id if graph else None,
        connection_id=connection.id,
        llm=picked,
        title="",
        agent_id=agent.id,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return await _out(session, row)


class SessionSummary(SessionOut):
    """A session in a list across Graphs, with the engine's counters; Studio only formats them."""

    state: str  # ``running`` while a turn runs, ``stopped`` when the last was stopped, else ``answered``
    turns: int
    calls: int
    failed: int  # calls that did not end ``ok``
    tokens_in: int
    tokens_out: int
    took_ms: float  # from the first turn's start to the last turn's end
    last_turn_at: datetime | None


class SessionPage(BaseModel):
    """One page of the person's sessions in every Graph, with how many match."""

    sessions: list[SessionSummary]
    total: int
    graphs: list[str]  # every Graph the person has a session in, for the filter
    llms: list[str]  # every LLM they have used, for the filter


def _summary(out: SessionOut, turns: list[Turn]) -> SessionSummary:
    """``out`` with the counters of ``turns`` (oldest first)."""
    calls = [c for t in turns for c in t.tools]
    last = turns[-1] if turns else None
    took = (last.created_at - turns[0].created_at).total_seconds() * 1000 + last.took_ms if last else 0.0
    state = (
        "running"
        if any(t.state in (TurnState.RUNNING, TurnState.WAITING) for t in turns)
        else "stopped"
        if last and last.state is TurnState.STOPPED
        else "answered"
    )
    return SessionSummary(
        **out.model_dump(),
        state=state,
        turns=len(turns),
        calls=len(calls),
        failed=sum(c.get("outcome") != "ok" for c in calls),
        tokens_in=sum(t.tokens_in for t in turns),
        tokens_out=sum(t.tokens_out for t in turns),
        took_ms=round(took, 1),
        last_turn_at=last.created_at if last else None,
    )


async def list_all_sessions(
    session: AsyncSession,
    principal: Principal,
    *,
    agent_id: uuid.UUID | None = None,
    own_agents: bool = False,
    graph: str | None = None,
    llm: str | None = None,
    state: str | None = None,
    failed: bool = False,
    q: str | None = None,
    offset: int = 0,
    limit: int = 12,
) -> SessionPage:
    """The person's sessions in every Graph and on none, the latest turn first, filtered by agent, Graph, LLM, state,
    a failed call and title, and paged; never another person's.

    ``own_agents`` adds the person's conversations with their own agents (not a built-in), in any Graph or none, to
    ``agent_id``'s sessions: the Agents built-in's History lists both, as **Open the conversation** opens them there.
    """
    from invana.backend.ai.agents import Agent  # noqa: PLC0415 — agents reads sessions

    query = (
        select(Session)
        .outerjoin(Graph, Graph.id == Session.graph_id)
        .where(Session.user_id == principal.user_id)
        .order_by(Session.updated_at.desc())
    )
    which = []
    if agent_id:
        which.append(Session.agent_id == agent_id)
    if own_agents:
        own = select(Agent.id).where(Agent.user_id == principal.user_id, Agent.builtin_key.is_(None))
        which.append(and_(Session.source == Source.CONVERSATION, Session.agent_id.in_(own)))
    if which:
        query = query.where(or_(*which))
    if graph:
        query = query.where(Graph.name == graph)
    if llm:
        query = query.where(Session.llm == llm)
    if q:
        query = query.where(Session.title.ilike(f"%{q}%"))
    found: list[SessionSummary] = []
    for row in await session.scalars(query):
        turns = list(await session.scalars(select(Turn).where(Turn.session_id == row.id).order_by(Turn.n)))
        summary = _summary(await _out(session, row), turns)
        if (state and summary.state != state) or (failed and not summary.failed):
            continue
        found.append(summary)
    kept = (
        await session.execute(
            select(Graph.name, Session.llm)
            .outerjoin(Graph, Graph.id == Session.graph_id)
            .where(Session.user_id == principal.user_id)
            .distinct()
        )
    ).all()
    return SessionPage(
        sessions=found[offset : offset + limit],
        total=len(found),
        graphs=sorted({g for g, _ in kept if g is not None}),
        llms=sorted({m for _, m in kept}),
    )


async def own_session(session: AsyncSession, principal: Principal, session_id: uuid.UUID) -> Session:
    """The person's session ``session_id``; another person's is not found."""
    row = await session.get(Session, session_id)
    if row is None or row.user_id != principal.user_id:
        raise NotFound(f"No session {session_id}.")
    return row


STALE_TURN = timedelta(minutes=15)


async def fail_stale_turns(session: AsyncSession) -> int:
    """Mark every turn still ``running`` after ``STALE_TURN`` as ``failed``, and say how many.

    A turn the engine was running when it stopped is never settled; without this its session says
    ``running`` for ever and refuses a new question. A turn younger than ``STALE_TURN`` may belong to
    another engine, so it is left.
    """
    result = await session.execute(
        update(Turn)
        .where(Turn.state == TurnState.RUNNING, Turn.created_at < utcnow() - STALE_TURN)
        .values(state=TurnState.FAILED)
    )
    return int(result.rowcount or 0)


def _ended(turn: Turn) -> datetime:
    """When ``turn`` finished: it began at ``created_at`` and took ``took_ms``."""
    return turn.created_at + timedelta(milliseconds=turn.took_ms)


def _gap(previous: Turn, began: datetime, steps: list[Any]) -> tuple[float, float]:
    """The gap between ``previous`` ending and the next turn beginning, as (approval, idle) in ms.

    The *approval* is how long the person took to decide: from the answer's end until its last step was decided,
    or until the next turn began when a step was still open. The rest of the gap is *idle*: nothing was
    happening. An answer with no steps has no approval.
    """
    gap = max(0.0, (began - _ended(previous)).total_seconds() * 1000)
    if not steps:
        return 0.0, gap
    decided = [s.decided_at for s in steps if s.decided_at is not None]
    still_open = len(decided) < len(steps)
    until = began if still_open or not decided else min(max(decided), began)
    approval = min(gap, max(0.0, (until - _ended(previous)).total_seconds() * 1000))
    return approval, gap - approval


async def inherited(session: AsyncSession, row: Session) -> list[Turn]:
    """The turns a fork reads before its own: its parent's up to ``forked_at_turn``, up the chain; none otherwise.

    Nothing is copied: the turns stay their parent's, so clearing the parent clears them here too.
    """
    if row.forked_from is None or row.forked_at_turn is None:
        return []
    parent = await session.get(Session, row.forked_from)
    if parent is None:
        return []
    above = [t for t in await inherited(session, parent) if t.n <= row.forked_at_turn]
    own = await session.scalars(
        select(Turn).where(Turn.session_id == parent.id, Turn.n <= row.forked_at_turn).order_by(Turn.n)
    )
    return [*above, *own]


async def conversation(session: AsyncSession, row: Session) -> list[Turn]:
    """Every turn the session reads, oldest first: a fork's inherited ones, then its own."""
    own = await session.scalars(select(Turn).where(Turn.session_id == row.id).order_by(Turn.n))
    return [*await inherited(session, row), *own]


async def get_session(session: AsyncSession, principal: Principal, session_id: uuid.UUID) -> SessionDetail:
    """The person's session with its turns."""
    from invana.backend.ai.proposals import (  # noqa: PLC0415 - proposals import this module
        Proposal,
        ProposalStep,
        StepState,
    )

    row = await own_session(session, principal, session_id)
    out = await _out(session, row)
    turns = await conversation(session, row)
    ids = {t.session_id for t in turns} | {row.id}
    accepted = dict(
        (
            await session.execute(
                select(Proposal.turn_id, func.count())
                .join(ProposalStep, ProposalStep.proposal_id == Proposal.id)
                .where(Proposal.session_id.in_(ids), ProposalStep.state == StepState.ACCEPTED)
                .group_by(Proposal.turn_id)
            )
        ).all()
    )
    decisions: dict[uuid.UUID, list[ProposalStep]] = {}
    for step in await session.scalars(
        select(ProposalStep).join(Proposal, ProposalStep.proposal_id == Proposal.id).where(Proposal.session_id.in_(ids))
    ):
        proposal = await session.get(Proposal, step.proposal_id)
        decisions.setdefault(proposal.turn_id, []).append(step)
    shown = []
    previous: Turn | None = None
    for t in turns:
        turn = TurnOut.model_validate(t, from_attributes=True)
        if t.state is not TurnState.RUNNING:
            turn.report = run_report(t, accepted.get(t.id, 0), out.connection)
        if previous is not None:
            turn.approval_ms, turn.idle_ms = _gap(previous, t.created_at, decisions.get(previous.id, []))
        shown.append(turn)
        previous = t
    waiting = None
    if previous is not None and any(s.state is StepState.OPEN for s in decisions.get(previous.id, [])):
        waiting = max(0.0, (datetime.now(previous.created_at.tzinfo) - _ended(previous)).total_seconds() * 1000)
    hidden = await session_hidden(session, row)
    return SessionDetail(**out.model_dump(), turns=shown, hidden=hidden, approving_ms=waiting)


async def session_hidden(session: AsyncSession, row: Session) -> Hidden:
    """The Graph's models the session's agent's job or its LLM's cap keeps from the LLM, read now, so a policy saved
    since shows; none for a session on no Graph, or whose agent or LLM is gone."""
    if row.graph_id is None or row.agent_id is None or row.connection_id is None:
        return Hidden()
    graph = await session.get(Graph, row.graph_id)
    connection = await session.get(Connection, row.connection_id)
    if graph is None or connection is None:
        return Hidden()
    return await _hidden_of(session, row.user_id, row.agent_id, connection, graph)


async def _hidden_of(
    session: AsyncSession, user_id: uuid.UUID, agent_id: uuid.UUID, connection: Connection, graph: Graph
) -> Hidden:
    """What ``agent_id`` on ``connection`` would have hidden in ``graph``, whether that is every model, and the
    person's other in-use LLMs whose cap covers every model the cap hides."""
    reach = await compile_reach(session, agent_id=agent_id, destination=connection, graph=graph)
    found = (reach.hidden(m, connection=connection.name) for m in reach.models)
    items = [HiddenFromLlm.model_validate(item) for item in found if item is not None]
    every = bool(reach.models) and {h.model for h in items if h.type is None} >= set(reach.models)
    capped = {h.model for h in items if h.side == "cap"}
    llms: list[LlmThatReaches] = []
    if capped:
        models = await actives(session, graph)
        for other in await list_connections(session, user_id):
            if other.id == connection.id:
                continue
            on = sorted(llm for llm in (other.llm_access or {}) if in_use(other, llm))
            cap_id = await attached(session, connection_id=other.id) if on else None
            cap = await load_policy(session, cap_id) if cap_id else None
            if cap is not None and capped <= set(graph_view(cap, graph.id, models).models):
                llms += [LlmThatReaches(connection_id=other.id, connection=other.name, llm=llm) for llm in on]
    return Hidden(items=items, every=every, llms=llms)


async def hidden_before(session: AsyncSession, principal: Principal, agent_id: uuid.UUID, graph: Graph) -> Hidden:
    """What a new conversation with the person's agent in ``graph`` would have hidden from its LLM, before the first
    question: the agent's own LLM, else the person's ``assistant`` default; none when there is no LLM to think with."""
    from invana.backend.ai.agents import Agent  # noqa: PLC0415 — agents reads sessions

    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise NotFound("No such agent.")
    if agent.connection_id is not None:
        connection = await get_connection(session, agent.connection_id, principal.user_id)
    else:
        default = (await list_defaults(session, principal.user_id))[Job.ASSISTANT]
        if default is None:
            return Hidden()
        connection = default[0]
    return await _hidden_of(session, principal.user_id, agent.id, connection, graph)


class Problem(BaseModel):
    """Something that stops the agent's next question before it is asked: the engine's code and words."""

    code: str  # assistant.no_llm, assistant.llm_no_tools, access.no_job or access.no_cap
    detail: str
    connection_id: uuid.UUID | None = None  # access.no_cap: the LLM connection with no cap


class Readiness(BaseModel):
    """What would refuse a new conversation with the person's agent, read before the first question."""

    problems: list[Problem] = []


async def readiness_before(
    session: AsyncSession,
    pool: ConnectorPool,
    principal: Principal,
    agent_id: uuid.UUID,
    record: CallRecord | None = None,
) -> Readiness:
    """What would refuse a new conversation with the person's agent, in the order a turn meets it: no LLM to think
    with, an LLM that takes no tools, an agent with no job, an LLM with no cap. The same checks as starting a session
    and its first tool call, so the banner above the composer says what the first question would be refused for."""
    from invana.backend.ai.agents import Agent  # noqa: PLC0415 — agents reads sessions

    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise NotFound("No such agent.")
    problems: list[Problem] = []
    connection: Connection | None = None
    try:
        connection, _ = await assistant_llm(session, pool, principal, agent.connection_id, agent.llm, record)
    except (AssistantNoLlm, AssistantLlmNoTools, PermissionDenied, NotFound) as error:
        code = "assistant.llm_no_tools" if isinstance(error, AssistantLlmNoTools) else "assistant.no_llm"
        problems.append(Problem(code=code, detail=error.detail))
    if await attached(session, agent_id=agent.id) is None:
        problems.append(Problem(code="access.no_job", detail=f"{agent.name} has no job, so it sees nothing."))
    if connection is not None and await attached(session, connection_id=connection.id) is None:
        problems.append(
            Problem(
                code="access.no_cap",
                detail=f"Nothing is sent to {connection.name}: it has no cap.",
                connection_id=connection.id,
            )
        )
    return Readiness(problems=problems)


TEXT_OF_A_STEP = ("summary", "went_in", "came_back", "llm_saw")  # what a tool step kept of what was read and said


def without_text(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A turn's tool calls without their arguments and what was read: their names, outcomes and counts."""
    return [{**step, "arguments": {}, **dict.fromkeys(TEXT_OF_A_STEP, "")} for step in tools]


async def clear_text(session: AsyncSession, ids: list[uuid.UUID]) -> None:
    """Clear what the sessions kept in words: questions, answers, tool arguments and results, tool requests and
    proposals. A turn that waits for its person is stopped, its request denied.

    The sessions and their turns stay, so a board's provenance still says who asked, when, which LLM and which tools
    ran.
    """
    from invana.backend.ai.proposals import Proposal  # noqa: PLC0415 — proposals import this module
    from invana.backend.ai.tools.requests import ToolRequest, stop_waiting  # noqa: PLC0415 — requests reads sessions

    for session_id in ids:
        await stop_waiting(session, session_id)
    for turn in await session.scalars(select(Turn).where(Turn.session_id.in_(ids), Turn.question != "")):
        turn.question, turn.blocks, turn.context, turn.resume = "", [], [], None
        turn.tools = without_text(turn.tools)
    await session.execute(update(Session).where(Session.id.in_(ids)).values(title=""))
    await session.execute(delete(ToolRequest).where(ToolRequest.session_id.in_(ids)))
    await session.execute(delete(Proposal).where(Proposal.session_id.in_(ids)))  # and their steps
    await session.execute(delete(StepText).where(StepText.session_id.in_(ids)))  # what its steps sent
    await session.execute(delete(StandIn).where(StandIn.session_id.in_(ids)))  # and the values behind its stand-ins


async def clear_late(session: AsyncSession, turn: Turn) -> None:
    """Clear what a turn's loop saved after its conversation was cleared: its tool requests, its proposals and what
    its steps sent."""
    from invana.backend.ai.proposals import Proposal  # noqa: PLC0415 — proposals import this module
    from invana.backend.ai.tools.requests import ToolRequest  # noqa: PLC0415 — requests reads sessions

    steps = select(RunStep.id).where(RunStep.session_id == turn.session_id, RunStep.turn_n == turn.n)
    await session.execute(delete(ToolRequest).where(ToolRequest.turn_id == turn.id))
    await session.execute(delete(Proposal).where(Proposal.turn_id == turn.id))
    await session.execute(delete(StepText).where(StepText.step_id.in_(steps)))


def held() -> ColumnElement[bool]:
    """Whether the session is a board's conversation or one a fork reads from: cleared, never removed."""
    fork = aliased(Session)
    return or_(
        select(Board.id).where(Board.session_id == Session.id).exists(),
        select(fork.id).where(fork.forked_from == Session.id).exists(),
    )


async def delete_session(session: AsyncSession, principal: Principal, session_id: uuid.UUID) -> None:
    """Delete the person's session, its turns and its proposals; a board's, or one a fork reads, only loses its text,
    and its running or waiting turn is stopped."""
    from invana.backend.ai.agents import AgentNotRunning, stop_run  # noqa: PLC0415 — agents reads sessions

    row = await own_session(session, principal, session_id)
    if await session.scalar(select(Session.id).where(Session.id == row.id, held())):
        with suppress(AgentNotRunning):
            await stop_run(session, principal, row.id)
        await clear_text(session, [row.id])
        return
    await session.delete(row)
