"""The read-only views of Access and Agents: the map, what sees nothing, what limits a policy, who gains from a
change, and what an agent would get at each LLM.

Every answer is the compiled policy read for the caller's agents and destinations, over the Graphs the policies
cover; nothing is stored::

    out = await overview(session, principal, graph)            # the map: agents, policies, destinations
    blind = await sees_nothing(session, principal)             # agents with no job, destinations with no cap
    held = await limits(session, principal, policy_id)         # per agent and destination, what each cap holds back
    gains = await impact(session, principal, policy_id, tabs)  # who would get more from these tabs
    llms = await agent_llms(session, pool, principal, agent)   # each LLM, its cap, what the agent would get there
    where = await agent_destinations(session, principal, agent)  # every place it sends, its cap and what it gets
"""

import uuid
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai.agents import Agent, PolicyRef, builtins_of
from invana.backend.connectors.connections import Connection, connector_kind, list_connections
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.datasets.files import FileConnector
from invana.backend.connectors.sources.llm.access import Job, list_defaults
from invana.backend.core.db import utcnow
from invana.backend.core.errors import InvanaError
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.store import actives
from invana.backend.policies.compiled import Policy, Reach, attached, graph_view, load_policy, matches
from invana.backend.policies.destinations import destination_kind, is_private, private_networks
from invana.backend.policies.errors import PolicyNotFound
from invana.backend.policies.models import (
    LEVELS,
    MODES,
    AccessPolicy,
    AttachedAs,
    FileAccess,
    Level,
    Mode,
    PolicyAttachment,
    PolicyField,
    PolicyModel,
    PolicyRecords,
    RunStep,
    StepKind,
    StepState,
)
from invana.backend.policies.starter import ensure_starter
from invana.backend.policies.store import PolicyIn, check_tabs, own_policy, visible

BLOCKED_OVER = timedelta(hours=24)
SHOWN = 20  # the fields a held-back or gained list names; the rest are counted

type Kind = Literal["llm", "mcp"]


class Scope:
    """What the views read once per request: the caller's Graphs with their active models and labels."""

    def __init__(self) -> None:
        self.graphs: list[tuple[Graph, list[tuple[Model, Content]]]] = []
        self.private: dict[uuid.UUID, bool] = {}

    @classmethod
    async def load(cls, session: AsyncSession, principal: Principal) -> Scope:
        scope = cls()
        for graph in await session.scalars(select(Graph).where(Graph.owner_id == principal.user_id)):
            scope.graphs.append((graph, await actives(session, graph)))
        networks = await private_networks(session)
        for c in await list_connections(session, principal.user_id):
            if destination_kind(c) is not None:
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
    models: list[str]  # models the job reaches and the cap holds back whole
    files: bool  # the cap holds back file content the job reads


def held_back(scope: Scope, job: Policy | None, cap: Policy | None) -> Held:
    """What ``cap`` holds back from ``job`` across the caller's Graphs."""
    lowered, values, whole = [], 0, []
    for _, models, reach in scope.reaches(job, cap):
        for model, _content in models:
            job_has = reach.job_view is not None and model.name in reach.job_view.models
            cap_has = reach.cap_view is not None and model.name in reach.cap_view.models
            if job_has and not cap_has and model.name not in whole:
                whole.append(model.name)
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
        models=whole,
        files=bool(paths),
    )


async def _llm_of(session: AsyncSession, agent: Agent) -> uuid.UUID | None:
    if agent.connection_id is not None:
        return agent.connection_id
    default = (await list_defaults(session, agent.user_id))[Job.ASSISTANT]
    return default[0].id if default else None


async def llms_of(session: AsyncSession, agent: Agent) -> list[uuid.UUID]:
    """The LLM providers the agent sends to: its own (else the person's default), then its fallback."""
    found = [c for c in [await _llm_of(session, agent)] if c is not None]
    if agent.fallback_connection_id is not None and agent.fallback_connection_id not in found:
        found.append(agent.fallback_connection_id)
    return found


async def _destinations(session: AsyncSession, agent: Agent, job: Policy | None) -> list[uuid.UUID]:
    """Where the agent sends: its LLM providers (its own else the person's default, and its fallback) and the MCP
    servers its job names."""
    found = await llms_of(session, agent)
    if job is not None:
        found += [c for c in job.tools if c is not None and c not in found]  # None: Invana's own tools
    return found


async def _policy(session: AsyncSession, policy_id: uuid.UUID | None) -> Policy | None:
    return await load_policy(session, policy_id) if policy_id else None


class SeesNothing(BaseModel):
    """One agent with no job, or one LLM provider or MCP server with no cap; when it was added and its runs."""

    kind: Literal["agent", "llm", "mcp"]
    id: uuid.UUID
    name: str
    private: bool | None = None
    added_at: datetime
    runs: int  # an agent's runs, or the runs with a step sent to the destination


async def sees_nothing(session: AsyncSession, principal: Principal) -> list[SeesNothing]:
    """The caller's agents with no job, then their LLM providers and MCP servers with no cap."""
    from invana.backend.ai.sessions import Session  # noqa: PLC0415 — sessions reads agents

    await builtins_of(session, principal.user_id)
    out = []
    for a in await session.scalars(select(Agent).where(Agent.user_id == principal.user_id).order_by(Agent.name)):
        if await attached(session, agent_id=a.id) is None:
            runs = await session.scalar(select(func.count()).where(Session.agent_id == a.id))
            out.append(SeesNothing(kind="agent", id=a.id, name=a.name, added_at=a.created_at, runs=runs or 0))
    networks = await private_networks(session)
    for c in await list_connections(session, principal.user_id):
        kind = destination_kind(c)
        if kind is not None and await attached(session, connection_id=c.id) is None:
            runs = await session.scalar(
                select(func.count(func.distinct(RunStep.session_id))).where(RunStep.connection_id == c.id)
            )
            out.append(
                SeesNothing(
                    kind=kind,
                    id=c.id,
                    name=c.name,
                    private=await is_private(c, networks),
                    added_at=c.created_at,
                    runs=runs or 0,
                )
            )
    return out


class SendsTo(BaseModel):
    """One destination of an agent, and since when it sends there."""

    destination_id: uuid.UUID
    since: datetime | None  # its first step there after its last step to an LLM provider it no longer uses


class LastRefusal(BaseModel):
    """An agent's latest refused step: why, which side and what it was refused at."""

    refusal: str  # the access.* code
    side: str | None  # job · cap · people · settings
    target: str | None  # the field, path or tool
    at: datetime


class MapAgent(BaseModel):
    """An agent on the map: its job, where it sends and since when, and whether it can do its job."""

    id: uuid.UUID
    name: str
    builtin_key: str | None  # explore · model · access · agents for a built-in; null for the person's own
    job_id: uuid.UUID | None
    sends_to: list[SendsTo]
    status: Literal["ok", "sees_nothing", "blocked"]  # blocked: its last run was refused at a step
    refused_runs: int  # in the last 24 hours
    last_refusal: LastRefusal | None
    refused_runs_since: int  # runs with a refused step since its LLM provider's since
    writes: bool  # its job gives Read and write somewhere
    to_cloud: bool  # one of its destinations is Cloud


class MapField(BaseModel):
    """One field a policy gives above None."""

    field: str  # Type.field
    level: Level


class MapModel(BaseModel):
    """A model a policy reaches, the level of its fields not listed, and the fields it gives above None."""

    graph: str
    model: str
    level: Level
    field_count: int  # every field above None
    fields: list[MapField]  # the first few of them


class MapPath(BaseModel):
    """A path a policy reaches."""

    connection_id: uuid.UUID
    path: str
    access: FileAccess


class MapTool(BaseModel):
    """A tool a policy names, with its mode."""

    connection_id: uuid.UUID | None  # the MCP server; null for one of Invana's own tools
    tool: str
    mode: Mode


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


class GraphCount(BaseModel):
    """One of the person's Graphs and how many of their policies cover it."""

    graph: str
    policies: int  # with a model in it; the built-in covers every Graph


class Overview(BaseModel):
    """The map: agents → their jobs → what those reach; caps → the destinations they hold. ``graphs`` and ``total``
    count every policy the person may read, whatever the Graph filter."""

    agents: list[MapAgent]
    policies: list[MapPolicy]
    destinations: list[MapDestination]
    graphs: list[GraphCount]
    total: int  # policies the person may read


async def sends_since(
    session: AsyncSession, agent: Agent, llms: list[uuid.UUID], sends: list[uuid.UUID]
) -> list[SendsTo]:
    """Each destination with its first step there after the agent's last step to an LLM provider it no longer uses."""
    left = await session.scalar(
        select(func.max(RunStep.created_at)).where(
            RunStep.agent_id == agent.id,
            RunStep.kind == StepKind.LLM,
            RunStep.connection_id.is_not(None),
            RunStep.connection_id.not_in(llms) if llms else true(),
        )
    )
    out = []
    for destination_id in sends:
        first = select(func.min(RunStep.created_at)).where(
            RunStep.agent_id == agent.id, RunStep.connection_id == destination_id
        )
        if left is not None:
            first = first.where(RunStep.created_at > left)
        out.append(SendsTo(destination_id=destination_id, since=await session.scalar(first)))
    return out


async def last_refusal(session: AsyncSession, agent: Agent) -> LastRefusal | None:
    step = await session.scalar(
        select(RunStep)
        .where(RunStep.agent_id == agent.id, RunStep.state == StepState.REFUSED)
        .order_by(RunStep.created_at.desc(), RunStep.id.desc())
        .limit(1)
    )
    if step is None:
        return None
    detail = step.refusal_detail or {}
    return LastRefusal(
        refusal=step.refusal or "", side=detail.get("side"), target=detail.get("target"), at=step.created_at
    )


async def refused_runs_since(session: AsyncSession, agent: Agent, since: datetime | None) -> int:
    """Runs of the agent with a refused step at or after ``since``."""
    if since is None:
        return 0
    return (
        await session.scalar(
            select(func.count(func.distinct(RunStep.session_id))).where(
                RunStep.agent_id == agent.id, RunStep.state == StepState.REFUSED, RunStep.created_at >= since
            )
        )
        or 0
    )


def map_model(policy: Policy, graph: Graph, models: list[tuple[Model, Content]], row: PolicyModel) -> MapModel:
    """``row`` of ``policy`` with the fields it gives above None in ``graph``."""
    view = graph_view(policy, graph.id, models)
    model, content = next((m, c) for m, c in models if m.id == row.model_id)
    given = [
        MapField(field=f"{t.name}.{p.name}", level=level)
        for t in [*content.node_types, *content.edge_types]
        for p in t.properties
        if not (level := view.level(f"{model.name}.{t.name}", p.name)).unnamed
    ]
    return MapModel(
        graph=graph.name,
        model=model.name,
        level=row.default_level,
        field_count=len(given),
        fields=given[:SHOWN],
    )


async def policy_counts(session: AsyncSession, owner_id: uuid.UUID) -> tuple[int, dict[uuid.UUID, int]]:
    """The policies ``owner_id`` may read that cover their Graphs, in one grouped query: the built-in count, which
    covers every Graph, and per Graph id the person's own with a model in it. A Graph is covered by the sum, the same
    count as ``Overview.graphs``."""
    await ensure_starter(session)  # the built-in exists from the first read, as the overview makes it
    builtin = 1
    own = await session.execute(
        select(PolicyModel.graph_id, func.count(PolicyModel.policy_id.distinct()))
        .join(AccessPolicy, AccessPolicy.id == PolicyModel.policy_id)
        .where(AccessPolicy.owner_id == owner_id, AccessPolicy.builtin.is_(False))
        .group_by(PolicyModel.graph_id)
    )
    return builtin, {graph_id: n for graph_id, n in own.all()}  # noqa: C416 - a Result has keys(), so dict() misreads


async def overview(session: AsyncSession, principal: Principal, graph: Graph | None = None) -> Overview:
    """The map of the caller's agents, their policies and the built-in, and their LLM providers and MCP servers.

    With ``graph``, only the policies with a model in it, the agents whose job is one of them and the agents with no
    job; every destination stays, since a cap holds for every Graph.
    """
    await builtins_of(session, principal.user_id)
    scope = await Scope.load(session, principal)
    graphs = {g.id: (g, models) for g, models in scope.graphs}
    since = utcnow() - BLOCKED_OVER
    policies = []
    covering = dict.fromkeys(graphs, 0)
    total = 0
    for row in await session.scalars(
        select(AccessPolicy).where(visible(principal)).order_by(AccessPolicy.builtin.desc(), AccessPolicy.name)
    ):
        p = await load_policy(session, row.id)
        assert p is not None
        total += 1
        for graph_id in covering:
            if p.builtin or any(m.graph_id == graph_id for m in p.models):
                covering[graph_id] += 1
        if graph is not None and not p.builtin and not any(m.graph_id == graph.id for m in p.models):
            continue
        policies.append(
            MapPolicy(
                id=p.id,
                name=p.name,
                builtin=p.builtin,
                used_as=[],
                models=[
                    map_model(p, graphs[m.graph_id][0], graphs[m.graph_id][1], m)
                    for m in p.models
                    if m.graph_id in graphs and any(md.id == m.model_id for md, _ in graphs[m.graph_id][1])
                ],
                paths=[MapPath(connection_id=c, path=g, access=acc) for c, rows in p.paths.items() for g, acc in rows],
                tools=[MapTool(connection_id=c, tool=t, mode=m) for c, ts in p.tools.items() for t, m in ts.items()],
            )
        )
    kept = {p.id for p in policies}
    agents = []
    for a in await session.scalars(select(Agent).where(Agent.user_id == principal.user_id).order_by(Agent.name)):
        job_id = await attached(session, agent_id=a.id)
        if graph is not None and job_id is not None and job_id not in kept:
            continue
        job = await _policy(session, job_id)
        llms = await llms_of(session, a)
        sends = await _destinations(session, a, job)
        sends_to = await sends_since(session, a, llms, sends)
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
                builtin_key=a.builtin_key,
                job_id=job_id,
                sends_to=sends_to,
                status="sees_nothing" if job is None else "blocked" if last_refused else "ok",
                refused_runs=refused or 0,
                last_refusal=await last_refusal(session, a),
                refused_runs_since=await refused_runs_since(session, a, sends_to[0].since if llms else None),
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
    for policy in policies:
        policy.used_as = sorted(uses.get(policy.id, set()))
    destinations = [
        MapDestination(
            id=c.id,
            name=c.name,
            kind=destination_kind(c),  # type: ignore[arg-type]
            private=scope.private[c.id],
            cap_id=await attached(session, connection_id=c.id),
        )
        for c in await list_connections(session, principal.user_id)
        if c.id in scope.private
    ]
    counts = [GraphCount(graph=g.name, policies=covering[g.id]) for g, _ in graphs.values()]
    counts.sort(key=lambda c: c.graph)
    return Overview(agents=agents, policies=policies, destinations=destinations, graphs=counts, total=total)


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


class PathGain(BaseModel):
    """A path an agent would newly read, the job's glob that gives it, and the store's files it matches."""

    connection_id: uuid.UUID
    path: str
    job_path: str  # the job's glob that gives it; the same as ``path`` when it is what the job names
    files: int | None  # null: the store can't be listed
    more_files: bool  # the store holds more than the files listed


class Gain(BaseModel):
    """What one agent would get more of at one destination, were the policy changed; nothing says why it gains
    none."""

    agent_id: uuid.UUID
    agent: str
    destination_id: uuid.UUID
    destination: str
    kind: Kind
    private: bool
    fields: list[str]  # Model.Type.field, the first few
    more_fields: int
    paths: list[PathGain]
    tools: list[str]
    nothing: Literal["job"] | None  # its job gives none of what the change opens


def _job_glob(job: Policy, connection_id: uuid.UUID, path: str) -> str | None:
    """The job's most specific glob that matches ``path``, or None."""
    matched = [glob for glob, _ in job.paths.get(connection_id, ()) if matches(path, glob)]
    return max(matched, key=lambda g: len(g.replace("*", ""))) if matched else None


def _gained(
    scope: Scope, before: tuple[Policy | None, Policy | None], after: tuple[Policy | None, Policy | None]
) -> tuple[list[str], list[tuple[uuid.UUID, str, str]]]:
    """The fields and the paths ``(store, path, job glob)`` the agent reads after and not before.

    A path is tried from the job's globs and the cap's, so a job on ``cases/**`` gains a cap raised on
    ``cases/**/charge-sheet.pdf``.
    """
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
        tried = {(c, glob) for p in (j1, after[1]) if p for c, rows in p.paths.items() for glob, _ in rows}
        for connection_id, glob in sorted(tried, key=lambda k: (str(k[0]), k[1])):
            if (
                r1.path(connection_id, glob).access is not FileAccess.NONE
                and r0.path(connection_id, glob).access is FileAccess.NONE
            ):
                paths.append((connection_id, glob, _job_glob(j1, connection_id, glob) or glob))
    return fields, paths


async def _file_counts(
    session: AsyncSession, pool: ConnectorPool, principal: Principal, paths: list[tuple[uuid.UUID, str, str]]
) -> list[PathGain]:
    """Each path with the files it matches in its store, each store listed once; null when it can't be listed."""
    listed: dict[uuid.UUID, tuple[list[str], bool] | None] = {}
    out = []
    for connection_id, path, job_path in paths:
        if connection_id not in listed:
            listed[connection_id] = None
            connection = await session.get(Connection, connection_id)
            if connection is not None and issubclass(connector_kind(connection.kind), FileConnector):
                try:
                    store = await pool.guarded(connection, principal)
                    listed[connection_id] = await store.file_names()
                except InvanaError, OSError:
                    listed[connection_id] = None
        found = listed[connection_id]
        out.append(
            PathGain(
                connection_id=connection_id,
                path=path,
                job_path=job_path,
                files=sum(matches(n, path) for n in found[0]) if found else None,
                more_files=bool(found and found[1]),
            )
        )
    return out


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
        PolicyRecords(
            policy_id=base.id, graph_id=graphs[r.graph].id, type=r.type, filter=[f.model_dump() for f in r.where]
        )
        for r in tabs.records
    ]
    paths: dict[uuid.UUID, list[tuple[str, FileAccess]]] = {}
    for p in tabs.paths:
        paths.setdefault(p.connection_id, []).append((p.path, p.access))
    tools: dict[uuid.UUID | None, dict[str, Mode]] = {}
    for t in tabs.tools:
        tools.setdefault(t.connection_id, {})[t.tool] = t.mode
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


async def impact(
    session: AsyncSession, pool: ConnectorPool, principal: Principal, policy_id: uuid.UUID, tabs: PolicyIn
) -> list[Gain]:
    """Who would get more, and of what, were the policy's tabs these: every agent it is the job of, at every place
    it sends, and every agent that sends to a place it caps; one that gains nothing says why. A path an MCP server's cap
    newly reads lets its tool calls follow a read of it; each path counts the files it matches in its store."""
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
            destination = await session.get(Connection, destination_id)
            kind = destination_kind(destination) if destination else None
            if destination is None or kind is None:
                continue
            fields, paths = _gained(scope, (job, cap), (after if job_is else job, after if cap_is else cap))
            tools = []
            if job_is and job is not None:
                tools = [
                    t
                    for c, ts in after.tools.items()
                    for t, mode in ts.items()
                    if MODES.index(mode) > MODES.index(job.tool(c, t))
                ]
            gains = bool(fields or paths or tools)
            out.append(
                Gain(
                    agent_id=agent.id,
                    agent=agent.name,
                    destination_id=destination_id,
                    destination=destination.name,
                    kind=kind,
                    private=scope.private.get(destination_id, False),
                    fields=fields[:SHOWN],
                    more_fields=max(0, len(fields) - SHOWN),
                    paths=await _file_counts(session, pool, principal, paths),
                    tools=tools,
                    nothing=None if gains else "job",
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


type Gets = Literal["all", "some", "no_values", "nothing"]


def _gets(job: Policy | None, cap: Policy | None, held: Held | None) -> Gets | None:
    """What an agent with ``job`` gets where ``cap`` holds: null with no job, nothing with no cap."""
    if job is None:
        return None
    if cap is None:
        return "nothing"
    if held is not None and held.gets_all:
        return "all"
    if held is not None and held.values == 0:
        return "no_values"
    return "some"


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
        gets = _gets(job, cap, held)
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


class AgentDestination(BaseModel):
    """One place an agent sends: Private or Cloud, its cap, since when it sends there and what the agent gets."""

    destination_id: uuid.UUID
    name: str
    kind: Kind
    private: bool
    cap: PolicyRef | None  # null: it sees nothing, so nothing may be sent there
    since: datetime | None  # its first step there after it last sent to an LLM it no longer uses
    gets: Gets | None  # null with no job
    held: Held | None


async def agent_destinations(
    session: AsyncSession, principal: Principal, agent_id: uuid.UUID
) -> list[AgentDestination]:
    """Every place the agent sends, in order: its LLM, its fallback, then the MCP servers its job names."""
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise PolicyNotFound("No such agent.")
    job = await _policy(session, await attached(session, agent_id=agent.id))
    scope = await Scope.load(session, principal)
    sends = await _destinations(session, agent, job)
    out = []
    for sent in await sends_since(session, agent, await llms_of(session, agent), sends):
        connection = await session.get(Connection, sent.destination_id)
        kind = destination_kind(connection) if connection else None
        if connection is None or kind is None:
            continue
        cap = await _policy(session, await attached(session, connection_id=connection.id))
        held = held_back(scope, job, cap) if job is not None and cap is not None else None
        out.append(
            AgentDestination(
                destination_id=connection.id,
                name=connection.name,
                kind=kind,
                private=scope.private.get(connection.id, False),
                cap=PolicyRef(policy_id=cap.id, name=cap.name) if cap else None,
                since=sent.since,
                gets=_gets(job, cap, held),
                held=held,
            )
        )
    return out


class FolderAccess(BaseModel):
    """One folder of a store and what the policy gives the files directly in it."""

    folder: str  # "" for the store's top
    access: FileAccess  # the least any of its files gets: None always wins


class StoreView(BaseModel):
    """A store's folders as a policy sees them; ``listed`` false when the store can't be listed."""

    connection_id: uuid.UUID
    store: str
    listed: bool
    more: bool  # the store holds more files than were listed
    folders: list[FolderAccess]


async def store_view(
    session: AsyncSession, pool: ConnectorPool, principal: Principal, policy_id: uuid.UUID, connection_id: uuid.UUID
) -> StoreView:
    """Every folder of the caller's file store, from its first files, with the access the policy gives the files
    directly in it; a folder holding only folders takes what a new file in it would get."""
    await own_policy(session, principal, policy_id)
    policy = await load_policy(session, policy_id)
    connection = await session.get(Connection, connection_id)
    if policy is None or connection is None or connection.owner_id != principal.user_id:
        raise PolicyNotFound("No such store.")
    names: list[str] | None = None
    more = False
    if issubclass(connector_kind(connection.kind), FileConnector):
        try:
            names, more = await (await pool.guarded(connection, principal)).file_names()
        except InvanaError, OSError:
            names = None
    if names is None:
        return StoreView(connection_id=connection_id, store=connection.name, listed=False, more=False, folders=[])
    order = list(FileAccess)
    direct: dict[str, FileAccess] = {}  # folders holding a file: the least of their files
    above: set[str] = set()  # every folder on a file's path
    for name in names:
        parts = name.split("/")[:-1]
        above |= {"/".join(parts[:i]) for i in range(len(parts) + 1)}
        folder, got = "/".join(parts), policy.path(connection_id, name)
        direct[folder] = min(direct.get(folder, got), got, key=order.index)
    seen = {f: direct.get(f) or policy.path(connection_id, f"{f}/\x00" if f else "\x00") for f in above}
    folders = [FolderAccess(folder=f, access=a) for f, a in sorted(seen.items())]
    return StoreView(connection_id=connection_id, store=connection.name, listed=True, more=more, folders=folders)
