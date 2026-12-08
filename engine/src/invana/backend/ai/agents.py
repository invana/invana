"""Agents: the assistant set up for a job, its instructions, its skills and the LLM it runs on.

An agent is its person's, in every Graph. What it may see, change and call is its **job**, an access policy
attached to it; with none it sees nothing and cannot run. What it is offered is the tools of its **skills**. Each
person has four built-in agents, one per product (**Explore**, **Model**, **Access**, **Agents**), made on first read
with the policy **Metadata only** as their job; they can be renamed and tuned, never deleted::

    agent = Agent(user_id=user.id, name="Records finder", instructions="Find the records a question names.")
    explore, model, access, agents = await builtins_of(session, user.id)

A run is an ``assistant_sessions`` row with ``agent_id``; its steps are the gateway's ``run_steps``.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, Index, Text, UniqueConstraint, func, literal, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.auth.fresh import require_fresh
from invana.backend.access.identity.models import Principal
from invana.backend.ai.errors import AssistantLlmNoTools
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.guard import CallRecord
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.core.config import Settings
from invana.backend.core.db import Base, HasId, HasTimestamps, utcnow
from invana.backend.core.errors import Conflict, NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.destinations import is_private, private_networks
from invana.backend.policies.errors import AccessHidden
from invana.backend.policies.models import (
    AccessPolicy,
    AttachedAs,
    PolicyAttachment,
    RunStep,
    StepField,
    StepKind,
    StepState,
)
from invana.backend.policies.starter import ensure_starter

NEW_AGENT_SKILLS = ["graph.read", "files"]  # what an agent the person makes starts with


class Agent(HasId, HasTimestamps, Base):
    """Instructions, skills, the LLM they run on, and limits."""

    __tablename__ = "agents"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        Index(
            "uq_agents_user_id_builtin_key",
            "user_id",
            "builtin_key",
            unique=True,
            postgresql_where=text("builtin_key IS NOT NULL"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str]  # unique per person
    builtin_key: Mapped[str | None]  # the product of a built-in (explore · model · access · agents); null: the person's
    skills: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")  # offered their tools
    instructions: Mapped[str] = mapped_column(default="")
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("connections.id", ondelete="SET NULL")
    )  # null: the person's assistant default
    llm: Mapped[str | None]
    fallback_connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("connections.id", ondelete="SET NULL"))
    fallback_llm: Mapped[str | None]
    max_steps: Mapped[int | None]  # null: the person's
    max_tokens: Mapped[int | None]  # per LLM call; null: the person's
    max_run_tokens: Mapped[int | None]  # per run; null: no limit


async def _free_name(session: AsyncSession, user_id: uuid.UUID, name: str) -> None:
    """Rename the person's own agent named ``name``, if they have one, to ``<name> 2`` (or the next free number)."""
    own = await session.scalar(select(Agent).where(Agent.user_id == user_id, Agent.name == name))
    if own is None:
        return
    taken = set(await session.scalars(select(Agent.name).where(Agent.user_id == user_id)))
    own.name = next(f"{name} {n}" for n in range(2, len(taken) + 3) if f"{name} {n}" not in taken)
    await session.flush()


async def builtins_of(session: AsyncSession, user_id: uuid.UUID) -> list[Agent]:
    """The person's built-in assistants in product order, each one missing made with **Metadata only** as its job.

    An own agent already holding a built-in's name is renamed ``<name> 2`` first.
    """
    from invana.backend.ai.tools.registry import BUILTINS  # noqa: PLC0415 — the tools read agents

    def found() -> Any:
        return session.scalars(select(Agent).where(Agent.user_id == user_id, Agent.builtin_key.is_not(None)))

    held = {a.builtin_key: a for a in await found()}
    missing = [b for b in BUILTINS.values() if b.key not in held]
    if missing:
        starter = await ensure_starter(session)
        for b in missing:
            await _free_name(session, user_id, b.name)
            made = await session.scalar(
                insert(Agent)
                .values(
                    id=uuid.uuid7(), user_id=user_id, name=b.name, builtin_key=b.key, skills=[s.name for s in b.skills]
                )
                .on_conflict_do_nothing()
                .returning(Agent.id)
            )
            if made is not None:
                session.add(PolicyAttachment(policy_id=starter.id, agent_id=made, kind=AttachedAs.JOB))
        await session.flush()
        held = {a.builtin_key: a for a in await found()}
    return [held[k] for k in BUILTINS if k in held]


async def builtin_of(session: AsyncSession, user_id: uuid.UUID, key: str) -> Agent:
    """The person's built-in ``key`` (``explore``, ``model``, ``access``, ``agents``), made when missing."""
    return next(a for a in await builtins_of(session, user_id) if a.builtin_key == key)


class AgentNameTaken(Conflict):
    """The person already has an agent with this name."""

    code = "agent.name_taken"


class AgentLlmNoTools(ValidationFailed):
    """The LLM picked takes no tools, so the agent could not read the Graph."""

    code = "agent.llm_no_tools"


class AgentNoJob(Conflict):
    """The agent has no job, so it sees nothing and is not run."""

    code = "agent.no_job"


class AgentIn(BaseModel):
    """An agent as it is saved: its name, instructions, skills, LLM and limits; a field left null takes the
    person's. ``skills`` left out keeps the agent's, or gives a new one ``graph.read`` and ``files``."""

    name: str = Field(min_length=1, max_length=80)
    instructions: str = Field(default="", max_length=40_000)
    skills: list[str] | None = None  # names of registry skills
    connection_id: uuid.UUID | None = None
    llm: str | None = None
    fallback_connection_id: uuid.UUID | None = None
    fallback_llm: str | None = None
    max_steps: int | None = Field(default=None, ge=1, le=40)  # tool calls in one run
    max_tokens: int | None = Field(default=None, ge=256, le=32_000)  # answer length
    max_run_tokens: int | None = Field(default=None, ge=1_000, le=10_000_000)  # tokens in one run


class AgentNotRunning(Conflict):
    """The run has no turn running, so there is nothing to stop."""

    code = "agent.not_running"


class PolicyRef(BaseModel):
    """A policy by id and name."""

    policy_id: uuid.UUID
    name: str


class JobOut(BaseModel):
    """The policy attached to an agent as its job."""

    policy_id: uuid.UUID
    name: str
    drafted_for_it: bool = False  # the policy was made from this agent's instructions


class Limits(BaseModel):
    """The limits a run of the agent uses: its own, else the person's."""

    max_steps: int
    max_tokens: int
    max_run_tokens: int | None  # null: no limit


class AgentOut(AgentIn):
    """An agent with its job, the limits in effect, its LLM's story and the engine's counts of its runs."""

    id: uuid.UUID
    builtin_key: str | None  # explore · model · access · agents for a built-in; null for the person's own
    skills: list[str]
    connection: str | None  # the LLM provider's name
    fallback_connection: str | None  # the fallback provider's name
    in_effect: Limits
    job: JobOut | None  # null: it sees nothing
    runs: int  # in the last 30 days
    runs_since: int  # since the list's ``since``; 0 without one
    last_run_at: datetime | None
    sends_since: datetime | None  # its first step at its LLM after it last sent to an LLM it no longer uses
    refused_runs_since: int  # runs with a refused step since then
    created_at: datetime
    updated_at: datetime


RUNS_OVER = timedelta(days=30)


async def _job(session: AsyncSession, agent_id: uuid.UUID) -> JobOut | None:
    row = await session.execute(
        select(AccessPolicy.id, AccessPolicy.name, AccessPolicy.drafted_for)
        .join(PolicyAttachment, PolicyAttachment.policy_id == AccessPolicy.id)
        .where(PolicyAttachment.agent_id == agent_id, PolicyAttachment.kind == AttachedAs.JOB)
    )
    found = row.first()
    return JobOut(policy_id=found[0], name=found[1], drafted_for_it=found[2] == agent_id) if found else None


async def _name(session: AsyncSession, connection_id: uuid.UUID | None) -> str | None:
    connection = await session.get(Connection, connection_id) if connection_id else None
    return connection.name if connection else None


async def _out(session: AsyncSession, agent: Agent, settings: Settings, runs_from: datetime | None = None) -> AgentOut:
    from invana.backend.ai.preferences import turn_limits  # noqa: PLC0415 — preferences reads sessions
    from invana.backend.ai.sessions import Session  # noqa: PLC0415 — sessions reads agents
    from invana.backend.policies.overview import (  # noqa: PLC0415 — the overview reads agents
        llms_of,
        refused_runs_since,
        sends_since,
    )

    thirty_days = utcnow() - RUNS_OVER
    runs, from_, last = (
        await session.execute(
            select(
                func.count().filter(Session.created_at >= thirty_days),
                func.count().filter(Session.created_at >= runs_from) if runs_from else literal(0),
                func.max(Session.created_at),
            ).where(Session.agent_id == agent.id)
        )
    ).one()
    max_tokens, max_steps = await turn_limits(session, agent.user_id, settings)
    llms = await llms_of(session, agent)
    since = (await sends_since(session, agent, llms, llms[:1]))[0].since if llms else None
    return AgentOut(
        **AgentIn.model_validate(agent, from_attributes=True).model_dump(),
        id=agent.id,
        builtin_key=agent.builtin_key,
        connection=await _name(session, agent.connection_id),
        fallback_connection=await _name(session, agent.fallback_connection_id),
        in_effect=Limits(
            max_steps=agent.max_steps or max_steps,
            max_tokens=agent.max_tokens or max_tokens,
            max_run_tokens=agent.max_run_tokens,
        ),
        job=await _job(session, agent.id),
        runs=runs or 0,
        runs_since=from_ or 0,
        last_run_at=last,
        sends_since=since,
        refused_runs_since=await refused_runs_since(session, agent, since),
        created_at=agent.created_at,
        updated_at=agent.updated_at,
    )


async def _own(session: AsyncSession, principal: Principal, agent_id: uuid.UUID) -> Agent:
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise NotFound("No such agent.")
    return agent


async def list_agents(
    session: AsyncSession, principal: Principal, settings: Settings, *, since: datetime | None = None
) -> list[AgentOut]:
    """The person's agents, the built-ins first in product order, then by name; ``runs_since`` counts each one's runs
    from ``since``."""
    builtins = await builtins_of(session, principal.user_id)
    own = await session.scalars(
        select(Agent).where(Agent.user_id == principal.user_id, Agent.builtin_key.is_(None)).order_by(Agent.name)
    )
    return [await _out(session, a, settings, since) for a in [*builtins, *own]]


class AgentCounts(BaseModel):
    """How many agents the person has: the built-ins, and the ones they made."""

    builtin: int
    own: int


async def agent_counts(session: AsyncSession, principal: Principal) -> AgentCounts:
    """How many of the person's agents are built in and how many are their own, the built-ins made if missing."""
    await builtins_of(session, principal.user_id)
    builtin, own = (
        await session.execute(
            select(
                func.count().filter(Agent.builtin_key.is_not(None)),
                func.count().filter(Agent.builtin_key.is_(None)),
            ).where(Agent.user_id == principal.user_id)
        )
    ).one()
    return AgentCounts(builtin=builtin, own=own)


async def get_agent(session: AsyncSession, principal: Principal, settings: Settings, agent_id: uuid.UUID) -> AgentOut:
    """One of the person's agents."""
    return await _out(session, await _own(session, principal, agent_id), settings)


async def _check_llm(session: AsyncSession, pool: ConnectorPool, principal: Principal, data: AgentIn) -> None:
    from invana.backend.ai.sessions import assistant_llm  # noqa: PLC0415 — sessions reads agents

    for connection_id, llm in ((data.connection_id, data.llm), (data.fallback_connection_id, data.fallback_llm)):
        if (connection_id is None) != (llm is None):
            raise ValidationFailed("An LLM is named with its provider, or neither is.")
        if connection_id is not None:
            try:
                await assistant_llm(session, pool, principal, connection_id, llm)
            except AssistantLlmNoTools as error:
                raise AgentLlmNoTools(error.detail) from None


async def save_agent(
    session: AsyncSession,
    pool: ConnectorPool,
    principal: Principal,
    settings: Settings,
    data: AgentIn,
    agent_id: uuid.UUID | None = None,
) -> AgentOut:
    """Make an agent, or save one; it sees nothing until a job is attached. A skill that is not one is refused.
    Saving an agent with a job so that it sends to a Cloud LLM provider it did not send to (its LLM, else the person's
    default, or its fallback) needs a fresh sign-in."""
    from invana.backend.ai.tools.registry import SKILLS  # noqa: PLC0415 — the tools read agents
    from invana.backend.policies.overview import llms_of  # noqa: PLC0415 — overview reads agents

    if unknown := [s for s in data.skills or [] if s not in SKILLS]:
        raise ValidationFailed(f"{', '.join(unknown)} is not a skill; the skills are {', '.join(SKILLS)}.")
    agent = await _own(session, principal, agent_id) if agent_id else Agent(user_id=principal.user_id)
    before = set(await llms_of(session, agent)) if agent_id else set()
    with session.no_autoflush:  # a taken name is raised by the flush below, as agent.name_taken
        for key, value in data.model_dump(exclude={"skills"}).items():
            setattr(agent, key, value)
        if data.skills is not None or not agent_id:
            agent.skills = list(dict.fromkeys(data.skills if data.skills is not None else NEW_AGENT_SKILLS))
        if agent_id and await _job(session, agent.id) is not None:
            added = [c for c in await llms_of(session, agent) if c not in before]
            await _fresh_for_cloud(session, principal, added)
        await _check_llm(session, pool, principal, data)
    session.add(agent)
    try:
        await session.flush()
    except IntegrityError as error:
        raise AgentNameTaken(f"You already have an agent named {data.name!r}.") from error
    await session.refresh(agent)
    return await _out(session, agent, settings)


async def _fresh_for_cloud(session: AsyncSession, principal: Principal, connection_ids: list[uuid.UUID]) -> None:
    """Raise ``ReauthRequired`` unless the sign-in is fresh when one of ``connection_ids`` is a Cloud destination."""
    networks = await private_networks(session)
    for connection_id in connection_ids:
        connection = await session.get(Connection, connection_id)
        if connection is not None and not await is_private(connection, networks):
            require_fresh(principal)
            return


async def delete_agent(session: AsyncSession, principal: Principal, agent_id: uuid.UUID) -> None:
    """Delete an agent but a built-in; its runs stay and read "agent deleted"."""
    agent = await _own(session, principal, agent_id)
    if agent.builtin_key is not None:
        raise ValidationFailed(f"{agent.name} is built in: rename or tune it, it cannot be deleted.")
    await session.delete(agent)
    await session.flush()


async def start_run(
    session: AsyncSession,
    pool: ConnectorPool,
    principal: Principal,
    agent_id: uuid.UUID,
    graph: Graph,
    record: CallRecord | None = None,
) -> uuid.UUID:
    """Open a run of the agent in ``graph``: a session on its LLM (else the person's default); refused with no job."""
    from invana.backend.ai.sessions import Session, Source, assistant_llm  # noqa: PLC0415 — sessions reads agents

    agent = await _own(session, principal, agent_id)
    if await _job(session, agent.id) is None:
        raise AgentNoJob(f"{agent.name} has no job, so it sees nothing; attach a policy in Access first.")
    connection, llm = await assistant_llm(session, pool, principal, agent.connection_id, agent.llm, record)
    row = Session(
        user_id=principal.user_id,
        graph_id=graph.id,
        connection_id=connection.id,
        llm=llm,
        title="",
        agent_id=agent.id,
        source=Source.RUN_IT,
    )
    session.add(row)
    await session.flush()
    return row.id


RunSource = Literal["conversation", "run_it", "mcp"]  # a question in a conversation, Run it, or an MCP client


class FellBack(BaseModel):
    """Where a run went once its LLM was unavailable."""

    destination: str | None  # the fallback provider; null once it is deleted
    llm: str


class RunOut(BaseModel):
    """One run: which agent, where, on which LLM (and its fallback), and the engine's counts of its steps."""

    id: uuid.UUID
    agent_id: uuid.UUID | None
    agent: str  # "agent deleted" once it is gone
    graph: str | None  # null for a run on no Graph (Access, Agents)
    source: RunSource
    destination: str | None  # the LLM provider it sent to; null once it is deleted
    llm: str
    fell_back_to: FellBack | None  # its first step at an LLM that is not the run's own
    title: str
    state: str | None  # the last turn's: running · waiting · answered · stopped · failed
    steps: int
    refused: int
    tokens_in: int
    tokens_out: int
    tokens: int  # in and out
    created_at: datetime


class StepOut(BaseModel):
    """One step of a run, as the gateway wrote it."""

    id: uuid.UUID
    turn_n: int | None
    kind: StepKind
    name: str
    connection_id: uuid.UUID | None
    connection: str | None
    private: bool | None
    state: StepState
    refusal: str | None
    refusal_detail: dict[str, Any] | None
    fields: int  # how many fields it carried
    rows: int | None  # rows a query step answered
    tokens_in: int
    tokens_out: int
    took_ms: float
    created_at: datetime
    line: str  # the step in one line, the engine's words: "anthropic-main · claude-sonnet-5-5 · 1,180 tokens"


class RunTurn(BaseModel):
    """One question of a run and where it ended."""

    n: int
    question: str
    answer: list[dict[str, Any]]  # the answer's blocks, as the conversation shows them
    state: str
    limit: Literal["steps", "tokens"] | None  # the limit it ended at
    limit_at: int | None  # that limit's value then
    took_ms: float
    created_at: datetime
    stand_ins: int  # values its queries sent the LLM as stand-ins, swapped back in the answer for the person
    answer_line: str  # the answer in one line: "answered · 3 stand-ins swapped back for you"


class ByKind(BaseModel):
    """A run's steps, counted by kind."""

    llm: int = 0
    tool: int = 0
    query: int = 0
    file_read: int = 0
    file_write: int = 0
    file_undo: int = 0


class RunDetail(RunOut):
    """A run with its job and cap, its steps by kind, its duration, its questions and its steps, oldest first."""

    job: PolicyRef | None  # its first LLM step's
    cap: PolicyRef | None  # its first LLM step's
    by_kind: ByKind
    took_ms: float  # its turns'
    turns: list[RunTurn]
    run_steps: list[StepOut]


class RunTotals(BaseModel):
    """The runs matching the filters but the status: how many, refused at a step, running, and waiting."""

    runs: int
    refused: int
    running: int
    waiting: int  # the last turn waits for its person to decide a tool request


class RunPage(BaseModel):
    """One page of runs, newest first, how many match, and the totals."""

    runs: list[RunOut]
    total: int
    totals: RunTotals


RunStatus = Literal["running", "waiting", "answered", "stopped", "failed", "refused"]


async def list_runs(
    session: AsyncSession,
    principal: Principal,
    *,
    agent_id: uuid.UUID | None = None,
    status: RunStatus | None = None,
    source: RunSource | None = None,
    since: datetime | None = None,
    run_id: uuid.UUID | None = None,
    offset: int = 0,
    limit: int = 25,
) -> RunPage:
    """The person's runs, newest first: every agent's or one's, by status (``refused``: a step was refused), by
    source and started at or after ``since``."""
    from invana.backend.ai.sessions import Session, Turn, TurnState  # noqa: PLC0415 — sessions reads agents

    steps = (
        select(
            RunStep.session_id,
            func.count().label("steps"),
            func.count().filter(RunStep.state == StepState.REFUSED).label("refused"),
            func.sum(RunStep.tokens_in).label("tokens_in"),
            func.sum(RunStep.tokens_out).label("tokens_out"),
        )
        .where(RunStep.user_id == principal.user_id)
        .group_by(RunStep.session_id)
        .subquery()
    )
    last_state = (
        select(Turn.state).where(Turn.session_id == Session.id).order_by(Turn.n.desc()).limit(1).scalar_subquery()
    )
    query = (
        select(
            Session,
            Graph.name,
            Agent.name,
            last_state.label("state"),
            func.coalesce(steps.c.steps, 0),
            func.coalesce(steps.c.refused, 0).label("refused_steps"),
            func.coalesce(steps.c.tokens_in, 0),
            func.coalesce(steps.c.tokens_out, 0),
            Connection.name,
        )
        .outerjoin(Graph, Graph.id == Session.graph_id)
        .outerjoin(Agent, Agent.id == Session.agent_id)
        .outerjoin(Connection, Connection.id == Session.connection_id)
        .outerjoin(steps, steps.c.session_id == Session.id)
        .where(Session.user_id == principal.user_id)
    )
    if agent_id is not None:
        query = query.where(Session.agent_id == agent_id)
    if run_id is not None:
        query = query.where(Session.id == run_id)
    if source is not None:
        query = query.where(Session.source == source)
    if since is not None:
        query = query.where(Session.created_at >= since)
    has_refused = func.coalesce(steps.c.refused, 0) > 0
    all_ = query.subquery()
    counted = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(all_.c.refused_steps > 0),
                func.count().filter(all_.c.state == TurnState.RUNNING),
                func.count().filter(all_.c.state == TurnState.WAITING),
            ).select_from(all_)
        )
    ).one()
    if status == "refused":
        query = query.where(has_refused)
    elif status is not None:
        query = query.where(last_state == TurnState(status))
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await session.execute(query.order_by(Session.created_at.desc()).offset(offset).limit(limit))).all()
    fell = await _fell_back(session, principal, [r[0] for r in rows])
    return RunPage(
        runs=[_run(*r, fell_back_to=fell.get(r[0].id)) for r in rows],
        total=total or 0,
        totals=RunTotals(runs=counted[0], refused=counted[1], running=counted[2], waiting=counted[3]),
    )


def _run(
    s: Any,
    graph: str | None,
    agent: str | None,
    state: Any,
    steps: int,
    refused: int,
    tokens_in: int,
    tokens_out: int,
    destination: str | None,
    *,
    fell_back_to: FellBack | None = None,
) -> RunOut:
    return RunOut(
        id=s.id,
        agent_id=s.agent_id,
        agent=agent or "agent deleted",
        graph=graph,
        source=s.source.value,
        destination=destination,
        llm=s.llm,
        fell_back_to=fell_back_to,
        title=s.title,
        state=state.value if state is not None else None,
        steps=steps,
        refused=refused,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        tokens=tokens_in + tokens_out,
        created_at=s.created_at,
    )


async def _fell_back(session: AsyncSession, principal: Principal, runs: list[Any]) -> dict[uuid.UUID, FellBack]:
    """Per run, its first LLM step at another provider or LLM than the run's own."""
    if not runs:
        return {}
    own = {r.id: (r.connection_id, r.llm) for r in runs}
    steps = await session.execute(
        select(RunStep.session_id, RunStep.connection_id, RunStep.name)
        .where(RunStep.session_id.in_(own), RunStep.kind == StepKind.LLM)
        .order_by(RunStep.created_at, RunStep.id)
    )
    names: dict[uuid.UUID, str] = {}
    found: dict[uuid.UUID, FellBack] = {}
    for run_id, connection_id, name in steps:
        if run_id in found or (connection_id, name) == own[run_id]:
            continue
        if connection_id is not None and connection_id not in names:
            names[connection_id] = await _name(session, connection_id) or ""
        found[run_id] = FellBack(destination=names.get(connection_id) or None if connection_id else None, llm=name)
    return found


async def _policy_ref(session: AsyncSession, policy_id: uuid.UUID | None) -> PolicyRef | None:
    policy = await session.get(AccessPolicy, policy_id) if policy_id else None
    return PolicyRef(policy_id=policy.id, name=policy.name) if policy else None


def step_line(kind: StepKind, name: str, connection: str | None, state: StepState, **n: Any) -> str:
    """One step in one line: where it went, what it did and its figures, then how it ended when not sent."""
    took = f"{round(n['took_ms']):,} ms"
    where = connection or "the Graph"
    match kind:
        case StepKind.LLM:
            parts = [where, name, f"{n['tokens_in'] + n['tokens_out']:,} tokens"]
        case StepKind.QUERY:
            parts = [where, name] + ([f"{n['rows']:,} rows"] if n["rows"] is not None else []) + [took]
        case StepKind.TOOL:
            parts = [f"{where} \u203a {name}", took]
        case StepKind.FILE_READ if n["rows"] is not None:
            parts = [where, f"listed {name or 'the store'}", f"{n['rows']:,} files"]
        case StepKind.FILE_READ:
            parts = [where, f"read {name}", took]
        case StepKind.FILE_WRITE:
            parts = [where, f"wrote {name}", took]
        case _:
            parts = [where, f"put back {name}", took]
    if state is StepState.REFUSED and n.get("refusal") == AccessHidden.code:  # hidden · Landscape · Cloud safe (cap)
        detail = n["refusal_detail"] or {}
        return f"hidden · {detail.get('target')} · {detail.get('policy') or 'no policy'} ({detail.get('side')})"
    if state is StepState.REFUSED:
        detail = n["refusal_detail"] or {}
        by = detail.get("policy") or detail.get("side") or "a policy"
        parts = [*parts[:2], f"refused by {by}"]
    elif state is not StepState.SENT:
        parts.append(state.value)
    return " · ".join(parts)


def answer_line(state: str, stand_ins: int) -> str:
    """A turn's answer in one line."""
    if state != "answered":
        return state
    return f"answered · {stand_ins:,} stand-ins swapped back for you" if stand_ins else "answered"


async def get_run(session: AsyncSession, principal: Principal, run_id: uuid.UUID) -> RunDetail:
    """One of the person's runs with its steps, oldest first."""
    page = await list_runs(session, principal, run_id=run_id, limit=1)
    if not page.runs:
        raise NotFound("No such run.")
    summary = page.runs[0]
    mine = select(RunStep.id).where(RunStep.session_id == run_id)
    fields = (
        select(StepField.step_id, func.count().label("n"))
        .where(StepField.step_id.in_(mine))
        .group_by(StepField.step_id)
        .subquery()
    )
    names = {
        c.id: c.name for c in await session.scalars(select(Connection).where(Connection.owner_id == principal.user_id))
    }
    steps = await session.execute(
        select(RunStep, func.coalesce(fields.c.n, 0))
        .outerjoin(fields, fields.c.step_id == RunStep.id)
        .where(RunStep.session_id == run_id)
        .order_by(RunStep.id)
    )
    from invana.backend.ai.sessions import Turn  # noqa: PLC0415 — sessions reads agents

    turns = list(await session.scalars(select(Turn).where(Turn.session_id == run_id).order_by(Turn.n)))
    swapped = dict(
        (
            await session.execute(
                select(RunStep.turn_n, func.sum(StepField.stand_ins))
                .join(StepField, StepField.step_id == RunStep.id)
                .where(RunStep.session_id == run_id, RunStep.kind == StepKind.QUERY, RunStep.state == StepState.SENT)
                .group_by(RunStep.turn_n)
            )
        ).all()
    )
    steps = steps.all()
    first_llm = next((s for s, _ in steps if s.kind is StepKind.LLM), None)
    by_kind = ByKind()
    for s, _ in steps:
        setattr(by_kind, s.kind.value, getattr(by_kind, s.kind.value) + 1)
    return RunDetail(
        **summary.model_dump(),
        job=await _policy_ref(session, first_llm.job_policy_id) if first_llm else None,
        cap=await _policy_ref(session, first_llm.cap_policy_id) if first_llm else None,
        by_kind=by_kind,
        took_ms=sum(t.took_ms for t in turns),
        turns=[
            RunTurn(
                n=t.n,
                question=t.question,
                answer=t.blocks or [],
                state=t.state.value,
                limit=t.limit.value if t.limit else None,
                limit_at=t.limit_at,
                took_ms=t.took_ms,
                created_at=t.created_at,
                stand_ins=int(swapped.get(t.n) or 0),
                answer_line=answer_line(t.state.value, int(swapped.get(t.n) or 0)),
            )
            for t in turns
        ],
        run_steps=[
            StepOut(
                id=s.id,
                turn_n=s.turn_n,
                kind=s.kind,
                name=s.name,
                connection_id=s.connection_id,
                connection=names.get(s.connection_id) if s.connection_id else None,
                private=s.private,
                state=s.state,
                refusal=s.refusal,
                refusal_detail=s.refusal_detail,
                fields=n,
                rows=s.rows,
                tokens_in=s.tokens_in,
                tokens_out=s.tokens_out,
                took_ms=s.took_ms,
                created_at=s.created_at,
                line=step_line(
                    s.kind,
                    s.name,
                    names.get(s.connection_id) if s.connection_id else None,
                    s.state,
                    rows=s.rows,
                    tokens_in=s.tokens_in,
                    tokens_out=s.tokens_out,
                    took_ms=s.took_ms,
                    refusal=s.refusal,
                    refusal_detail=s.refusal_detail,
                ),
            )
            for s, n in steps
        ],
    )


async def stop_run(session: AsyncSession, principal: Principal, run_id: uuid.UUID) -> None:
    """Stop the run's running turn, which ends before its next step, or its waiting one, whose pending request is
    denied; what it read is kept."""
    from invana.backend.ai.sessions import Session, Turn, TurnState  # noqa: PLC0415 — sessions reads agents
    from invana.backend.ai.tools.requests import stop_waiting  # noqa: PLC0415 — requests reads sessions

    run = await session.get(Session, run_id)
    if run is None or run.user_id != principal.user_id:
        raise NotFound("No such run.")
    stopped = await session.execute(
        update(Turn)
        .where(Turn.session_id == run.id, Turn.state == TurnState.RUNNING)
        # the time so far: a loop still running overwrites it with its own when it ends, one that is gone does not
        .values(state=TurnState.STOPPED, took_ms=func.extract("epoch", func.now() - Turn.created_at) * 1000)
        .returning(Turn.n)
    )
    if not stopped.all() and not await stop_waiting(session, run.id):
        raise AgentNotRunning("This run has no turn running or waiting.")
