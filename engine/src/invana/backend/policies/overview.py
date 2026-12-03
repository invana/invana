"""The read-only views of Access and Agents: the map, what sees nothing, what limits a policy, who gains from a
change, and what an agent would get at each LLM.

Every answer is the compiled policy read for the caller's agents and destinations, over the Graphs the policies
cover; nothing is stored::

    out = await overview(session, principal)                   # the map: agents, policies, destinations
    blind = await sees_nothing(session, principal)             # agents with no job, destinations with no cap
    held = await limits(session, principal, policy_id)         # per agent and destination, what each cap holds back
    gains = await impact(session, principal, policy_id, tabs)  # who would get more from these tabs
    llms = await agent_llms(session, pool, principal, agent)   # each LLM, its cap, what the agent would get there
"""

import uuid
from datetime import timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai.agents import Agent, assistant_of
from invana.backend.connectors.connections import Connection, connector_kind, list_connections
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.access import Job, list_defaults
from invana.backend.connectors.sources.llm.base import LlmProvider
from invana.backend.connectors.sources.tools.base import ToolConnector
from invana.backend.core.db import utcnow
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.scope.guardrails import guarded
from invana.backend.policies.compiled import Policy, Reach, attached, graph_view, load_policy
from invana.backend.policies.destinations import is_private, private_networks
from invana.backend.policies.errors import PolicyNotFound
from invana.backend.policies.models import (
    LEVELS,
    AccessPolicy,
    AttachedAs,
    FileAccess,
    Level,
    PolicyAttachment,
    PolicyField,
    PolicyModel,
    PolicyRecords,
    RunStep,
    StepState,
)
from invana.backend.policies.store import PolicyIn, check_tabs, own_policy, visible

BLOCKED_OVER = timedelta(hours=24)
SHOWN = 20  # the fields a held-back or gained list names; the rest are counted

type Kind = Literal["llm", "mcp"]


def _kind(connection: Connection) -> Kind | None:
    cls = connector_kind(connection.kind)
    if issubclass(cls, LlmProvider):
        return "llm"
    if issubclass(cls, ToolConnector):
        return "mcp"
    return None


class Scope:
    """What the views read once per request: the caller's Graphs with their active models, guardrails and labels."""

    def __init__(self) -> None:
        self.graphs: list[tuple[Graph, list[tuple[Model, Content]]]] = []
        self.people: dict[uuid.UUID, object] = {}
        self.private: dict[uuid.UUID, bool] = {}

    @classmethod
    async def load(cls, session: AsyncSession, principal: Principal) -> Scope:
        scope = cls()
        for graph in await session.scalars(select(Graph).where(Graph.owner_id == principal.user_id)):
            scope.graphs.append((graph, await actives(session, graph)))
            scope.people[graph.id] = await guarded(session, graph)
        networks = await private_networks(session)
        for c in await list_connections(session, principal.user_id):
            if _kind(c) is not None:
                scope.private[c.id] = await is_private(c, networks)
        return scope

    def reaches(self, job: Policy | None, cap: Policy | None) -> list[tuple[Graph, list[tuple[Model, Content]], Reach]]:
        """A ``Reach`` per Graph for this job and cap."""
        out = []
        for graph, models in self.graphs:
            reach = Reach(
                job=job,
                cap=cap,
                job_view=graph_view(job, graph.id, models) if job else None,
                cap_view=graph_view(cap, graph.id, models) if cap else None,
                people=self.people[graph.id],  # type: ignore[arg-type]
            )
            out.append((graph, models, reach))
        return out


def _fields(models: list[tuple[Model, Content]]) -> list[tuple[str, str]]:
    return [
        (f"{m.name}.{t.name}", p.name) for m, c in models for t in [*c.node_types, *c.edge_types] for p in t.properties
    ]


class Held(BaseModel):
    """What a destination's cap holds back from what an agent's job gives: fields lowered, paths closed."""

    fields: list[str]  # Model.Type.field, the first few
    more_fields: int  # the rest, counted
    paths: list[str]
    values: int  # fields the agent still gets values of (Masked or Readable) there
    gets_all: bool  # nothing is held back


def held_back(scope: Scope, job: Policy | None, cap: Policy | None) -> Held:
    """What ``cap`` holds back from ``job`` across the caller's Graphs."""
    lowered, values = [], 0
    for _, models, reach in scope.reaches(job, cap):
        for type_name, prop in _fields(models):
            r = reach.field(type_name, prop)
            if r.limited_by == "cap" and r.job is not None and LEVELS.index(r.job) > LEVELS.index(r.level):  # type: ignore[arg-type]
                lowered.append(f"{type_name}.{prop}")
            if r.level in (Level.MASKED, Level.READABLE):
                values += 1
    paths = []
    if job is not None:
        reach = Reach(job=job, cap=cap)
        for connection_id, rows in job.paths.items():
            for glob, access in rows:
                if access is not FileAccess.NONE and reach.path(connection_id, glob).limited_by == "cap":
                    paths.append(glob)
    return Held(
        fields=lowered[:SHOWN],
        more_fields=max(0, len(lowered) - SHOWN),
        paths=paths,
        values=values,
        gets_all=not lowered and not paths,
    )


async def _llm_of(session: AsyncSession, agent: Agent) -> uuid.UUID | None:
    if agent.connection_id is not None:
        return agent.connection_id
    default = (await list_defaults(session, agent.user_id))[Job.ASSISTANT]
    return default[0].id if default else None


async def _destinations(session: AsyncSession, agent: Agent, job: Policy | None) -> list[uuid.UUID]:
    """Where the agent sends: its LLM provider (else the person's default) and the MCP servers its job names."""
    found = [c for c in [await _llm_of(session, agent)] if c is not None]
    if job is not None:
        found += [c for c in job.tools if c not in found]
    return found


async def _policy(session: AsyncSession, policy_id: uuid.UUID | None) -> Policy | None:
    return await load_policy(session, policy_id) if policy_id else None


class SeesNothing(BaseModel):
    """One agent with no job, or one LLM provider or MCP server with no cap."""

    kind: Literal["agent", "llm", "mcp"]
    id: uuid.UUID
    name: str
    private: bool | None = None


async def sees_nothing(session: AsyncSession, principal: Principal) -> list[SeesNothing]:
    """The caller's agents with no job, then their LLM providers and MCP servers with no cap."""
    await assistant_of(session, principal.user_id)
    out = [
        SeesNothing(kind="agent", id=a.id, name=a.name)
        for a in await session.scalars(select(Agent).where(Agent.user_id == principal.user_id).order_by(Agent.name))
        if await attached(session, agent_id=a.id) is None
    ]
    networks = await private_networks(session)
    for c in await list_connections(session, principal.user_id):
        kind = _kind(c)
        if kind is not None and await attached(session, connection_id=c.id) is None:
            out.append(SeesNothing(kind=kind, id=c.id, name=c.name, private=await is_private(c, networks)))
    return out


class MapAgent(BaseModel):
    """An agent on the map: its job, where it sends, and whether it can do its job."""

    id: uuid.UUID
    name: str
    builtin: bool
    job_id: uuid.UUID | None
    sends_to: list[uuid.UUID]
    status: Literal["ok", "sees_nothing", "blocked"]  # blocked: its last run was refused at a step
    refused_runs: int  # in the last 24 hours
    writes: bool  # its job gives Read and write somewhere
    to_cloud: bool  # one of its destinations is Cloud


class MapModel(BaseModel):
    """A model a policy reaches, and the level of its fields not listed."""

    graph: str
    model: str
    level: Level


class MapPath(BaseModel):
    """A path a policy reaches."""

    connection_id: uuid.UUID
    path: str
    access: FileAccess


class MapTool(BaseModel):
    """A tool a policy switches."""

    connection_id: uuid.UUID
    tool: str
    on: bool


class MapPolicy(BaseModel):
    """A policy on the map and what it reaches."""

    id: uuid.UUID
    name: str
    used_as: list[AttachedAs]
    builtin: bool
    models: list[MapModel]
    paths: list[MapPath]
    tools: list[MapTool]


class MapDestination(BaseModel):
    """An LLM provider or MCP server, its cap and whether it is Private."""

    id: uuid.UUID
    name: str
    kind: Kind
    private: bool
    cap_id: uuid.UUID | None


class Overview(BaseModel):
    """The map: agents → their jobs → what those reach; caps → the destinations they hold."""

    agents: list[MapAgent]
    policies: list[MapPolicy]
    destinations: list[MapDestination]


async def overview(session: AsyncSession, principal: Principal) -> Overview:
    """The map of the caller's agents, their policies and the built-in, and their LLM providers and MCP servers."""
    await assistant_of(session, principal.user_id)
    scope = await Scope.load(session, principal)
    graph_names = {g.id: g.name for g, _ in scope.graphs}
    model_names = {m.id: m.name for _, models in scope.graphs for m, _ in models}
    since = utcnow() - BLOCKED_OVER
    agents = []
    for a in await session.scalars(select(Agent).where(Agent.user_id == principal.user_id).order_by(Agent.name)):
        job_id = await attached(session, agent_id=a.id)
        job = await _policy(session, job_id)
        sends = await _destinations(session, a, job)
        refused = await session.scalar(
            select(func.count(func.distinct(RunStep.session_id))).where(
                RunStep.agent_id == a.id, RunStep.state == StepState.REFUSED, RunStep.created_at >= since
            )
        )
        last = await session.scalar(
            select(RunStep.session_id).where(RunStep.agent_id == a.id).order_by(RunStep.id.desc()).limit(1)
        )
        last_refused = last is not None and bool(
            await session.scalar(
                select(func.count()).where(RunStep.session_id == last, RunStep.state == StepState.REFUSED)
            )
        )
        agents.append(
            MapAgent(
                id=a.id,
                name=a.name,
                builtin=a.builtin,
                job_id=job_id,
                sends_to=sends,
                status="sees_nothing" if job is None else "blocked" if last_refused else "ok",
                refused_runs=refused or 0,
                writes=bool(
                    job and any(acc is FileAccess.READ_WRITE for rows in job.paths.values() for _, acc in rows)
                ),
                to_cloud=any(scope.private.get(c) is False for c in sends),
            )
        )
    uses: dict[uuid.UUID, set[AttachedAs]] = {}
    mine = {a.id for a in agents} | set(scope.private)
    for row in await session.scalars(select(PolicyAttachment)):
        if row.agent_id in mine or row.connection_id in mine:
            uses.setdefault(row.policy_id, set()).add(row.kind)
    policies = []
    for row in await session.scalars(
        select(AccessPolicy).where(visible(principal)).order_by(AccessPolicy.builtin.desc(), AccessPolicy.name)
    ):
        p = await load_policy(session, row.id)
        assert p is not None
        policies.append(
            MapPolicy(
                id=p.id,
                name=p.name,
                builtin=p.builtin,
                used_as=sorted(uses.get(p.id, set())),
                models=[
                    MapModel(graph=graph_names[m.graph_id], model=model_names[m.model_id], level=m.default_level)
                    for m in p.models
                    if m.graph_id in graph_names and m.model_id in model_names
                ],
                paths=[MapPath(connection_id=c, path=g, access=acc) for c, rows in p.paths.items() for g, acc in rows],
                tools=[MapTool(connection_id=c, tool=t, on=on) for c, ts in p.tools.items() for t, on in ts.items()],
            )
        )
    destinations = [
        MapDestination(
            id=c.id,
            name=c.name,
            kind=_kind(c),  # type: ignore[arg-type]
            private=scope.private[c.id],
            cap_id=await attached(session, connection_id=c.id),
        )
        for c in await list_connections(session, principal.user_id)
        if c.id in scope.private
    ]
    return Overview(agents=agents, policies=policies, destinations=destinations)


class Limit(BaseModel):
    """One agent the policy is the job of, at one destination: the cap there and what it holds back."""

    agent_id: uuid.UUID
    agent: str
    destination_id: uuid.UUID
    destination: str
    private: bool
    cap: str | None  # null: nothing is sent there
    held: Held


async def limits(session: AsyncSession, principal: Principal, policy_id: uuid.UUID) -> list[Limit]:
    """For each of the caller's agents this policy is the job of, at each place it sends, what that cap holds back."""
    await own_policy(session, principal, policy_id)
    job = await load_policy(session, policy_id)
    if job is None:
        raise PolicyNotFound("No such policy.")
    scope = await Scope.load(session, principal)
    out = []
    agents = await session.scalars(
        select(Agent)
        .join(PolicyAttachment, PolicyAttachment.agent_id == Agent.id)
        .where(PolicyAttachment.policy_id == policy_id, Agent.user_id == principal.user_id)
        .order_by(Agent.name)
    )
    for agent in agents:
        for destination_id in await _destinations(session, agent, job):
            destination = await session.get(Connection, destination_id)
            if destination is None:
                continue
            cap = await _policy(session, await attached(session, connection_id=destination_id))
            out.append(
                Limit(
                    agent_id=agent.id,
                    agent=agent.name,
                    destination_id=destination.id,
                    destination=destination.name,
                    private=scope.private.get(destination.id, False),
                    cap=cap.name if cap else None,
                    held=held_back(scope, job, cap),
                )
            )
    return out


class Gain(BaseModel):
    """What one agent would get more of at one destination, were the policy changed."""

    agent_id: uuid.UUID
    agent: str
    destination_id: uuid.UUID
    destination: str
    private: bool
    fields: list[str]  # Model.Type.field, the first few
    more_fields: int
    paths: list[str]
    tools: list[str]


def _gained(
    scope: Scope, before: tuple[Policy | None, Policy | None], after: tuple[Policy | None, Policy | None]
) -> tuple[list[str], list[str]]:
    was, now = scope.reaches(*before), scope.reaches(*after)
    fields = []
    for (_, models, r0), (_, _, r1) in zip(was, now, strict=True):
        for type_name, prop in _fields(models):
            a, b = r0.field(type_name, prop).level, r1.field(type_name, prop).level
            if LEVELS.index(b) > LEVELS.index(a):  # type: ignore[arg-type]
                fields.append(f"{type_name}.{prop}")
    paths = []
    j1 = after[0]
    if j1 is not None:
        r0, r1 = Reach(job=before[0], cap=before[1]), Reach(job=after[0], cap=after[1])
        for connection_id, rows in j1.paths.items():
            for glob, _ in rows:
                if (
                    r1.path(connection_id, glob).access is not FileAccess.NONE
                    and r0.path(connection_id, glob).access is FileAccess.NONE
                ):
                    paths.append(glob)
    return fields, paths


async def policy_from(session: AsyncSession, principal: Principal, base: Policy, tabs: PolicyIn) -> Policy:
    """``base`` with ``tabs`` in place of its rows, as the compiled policy would read it; nothing is saved."""
    graphs = await check_tabs(session, principal, tabs)
    rows_m, rows_f, rows_r = [], [], []
    for m in tabs.models:
        graph = graphs[m.graph]
        model_id = await session.scalar(select(Model.id).where(Model.graph_id == graph.id, Model.name == m.model))
        rows_m.append(
            PolicyModel(policy_id=base.id, graph_id=graph.id, model_id=model_id, default_level=m.default_level)
        )
    rows_f = [
        PolicyField(policy_id=base.id, graph_id=graphs[f.graph].id, target=f.target, level=f.level) for f in tabs.fields
    ]
    rows_r = [
        PolicyRecords(policy_id=base.id, graph_id=graphs[r.graph].id, type=r.type, filter=r.filter)
        for r in tabs.records
    ]
    paths: dict[uuid.UUID, list[tuple[str, FileAccess]]] = {}
    for p in tabs.paths:
        paths.setdefault(p.connection_id, []).append((p.path, p.access))
    tools: dict[uuid.UUID, dict[str, bool]] = {}
    for t in tabs.tools:
        tools.setdefault(t.connection_id, {})[t.tool] = t.on
    return Policy(
        id=base.id,
        name=tabs.name,
        version=base.version + 1,
        builtin=False,
        models=tuple(rows_m),
        fields=tuple(rows_f),
        records=tuple(rows_r),
        paths={k: tuple(v) for k, v in paths.items()},
        tools=tools,
    )


async def impact(session: AsyncSession, principal: Principal, policy_id: uuid.UUID, tabs: PolicyIn) -> list[Gain]:
    """Who would get more, and of what, were the policy's tabs these: every agent it is the job of, at every place
    it sends, and every agent that sends to a place it caps."""
    await own_policy(session, principal, policy_id)
    before = await load_policy(session, policy_id)
    if before is None:
        raise PolicyNotFound("No such policy.")
    after = await policy_from(session, principal, before, tabs)
    scope = await Scope.load(session, principal)
    out = []
    for agent in await session.scalars(select(Agent).where(Agent.user_id == principal.user_id).order_by(Agent.name)):
        job = await _policy(session, await attached(session, agent_id=agent.id))
        for destination_id in await _destinations(session, agent, job):
            cap = await _policy(session, await attached(session, connection_id=destination_id))
            job_is, cap_is = job is not None and job.id == policy_id, cap is not None and cap.id == policy_id
            if not (job_is or cap_is):
                continue
            fields, paths = _gained(scope, (job, cap), (after if job_is else job, after if cap_is else cap))
            tools = []
            if job_is and job is not None:
                tools = [t for c, ts in after.tools.items() for t, on in ts.items() if on and not job.tool(c, t)]
            if not (fields or paths or tools):
                continue
            destination = await session.get(Connection, destination_id)
            out.append(
                Gain(
                    agent_id=agent.id,
                    agent=agent.name,
                    destination_id=destination_id,
                    destination=destination.name if destination else "",
                    private=scope.private.get(destination_id, False),
                    fields=fields[:SHOWN],
                    more_fields=max(0, len(fields) - SHOWN),
                    paths=paths,
                    tools=tools,
                )
            )
    return out


class LlmChoice(BaseModel):
    """An LLM the agent may run on, its cap, and what the agent would get there."""

    connection_id: uuid.UUID
    connection: str
    llm: str
    title: str
    tools: bool
    default: bool
    private: bool
    cap: str | None  # null: it sees nothing, so nothing may be sent there
    gets: Literal["all", "some", "no_values", "nothing"] | None  # null for a new agent, or one with no job
    held: Held | None


async def agent_llms(
    session: AsyncSession, pool: ConnectorPool, principal: Principal, agent_id: uuid.UUID | None = None
) -> list[LlmChoice]:
    """Each LLM the caller may pick, with its cap and, for an agent with a job, what that agent would get there."""
    from invana.backend.ai.sessions import list_assistant_llms  # noqa: PLC0415 — sessions reads agents

    job = None
    if agent_id is not None:
        agent = await session.get(Agent, agent_id)
        if agent is None or agent.user_id != principal.user_id:
            raise PolicyNotFound("No such agent.")
        job = await _policy(session, await attached(session, agent_id=agent.id))
    scope = await Scope.load(session, principal)
    out = []
    for choice in await list_assistant_llms(session, pool, principal):
        cap = await _policy(session, await attached(session, connection_id=choice.connection_id))
        held = held_back(scope, job, cap) if job is not None and cap is not None else None
        gets = None
        if job is not None:
            if cap is None:
                gets = "nothing"
            elif held is not None and held.gets_all:
                gets = "all"
            elif held is not None and held.values == 0:
                gets = "no_values"
            else:
                gets = "some"
        out.append(
            LlmChoice(
                **choice.model_dump(),
                private=scope.private.get(choice.connection_id, False),
                cap=cap.name if cap else None,
                gets=gets,  # type: ignore[arg-type]
                held=held,
            )
        )
    return out
