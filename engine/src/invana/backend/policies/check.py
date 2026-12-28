"""Check access: what one agent gets where it sends, and which side limited each field, path and tool; and what
moving it to another LLM would change.

The answer is the compiled policy read for every property of the published models of each Graph the job has a model
in (or of the one Graph asked for), every path and tool the job or the cap names, beside the runs that carried each
field there in the last 30 days (``step_fields``), so a field allowed and never used is access to take back::

    out = await check_access(session, principal, agent_id=agent.id, destination_id=provider.id, graph=None)
    out.can_run                    # False: no job, or no cap where it sends
    out.fields[0].limited_by       # "cap": the destination's cap is what holds this field down
    out.since, out.refused_runs_since  # the banner: since when it sends there, and the runs refused since
    out.raise_                     # what the cap refused those runs that raising it would open

    moved = await move(session, principal, agent_id=agent.id, to_id=other.id, llm="llama3.1:70b")
    moved.fields                   # only the fields whose level changes, now and after
    moved.fresh                    # True: saving the move needs a fresh sign-in
"""

import uuid
from datetime import datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai.agents import Agent
from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.core.db import utcnow
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.store import actives
from invana.backend.policies.compiled import Policy, Reach, Side, attached, graph_view, load_policy
from invana.backend.policies.destinations import destination_kind, is_private, private_networks
from invana.backend.policies.models import FileAccess, Level, Mode, RunStep, StepField
from invana.backend.policies.overview import LastRefusal, last_refusal, llms_of, refused_runs_since, sends_since
from invana.backend.policies.raising import Raise, raise_of

USED_OVER = timedelta(days=30)


class FieldCheck(BaseModel):
    """One field: the job's level, the cap's, what the agent gets, who limited it, and its use in 30 days."""

    graph: str
    target: str  # Model.Type.field
    job: Level
    cap: Level
    gets: Level
    limited_by: Side | None
    used: int  # runs with a step that carried it here in 30 days


class PathCheck(BaseModel):
    """One path the job or the cap names."""

    connection_id: uuid.UUID
    path: str
    job: FileAccess
    cap: FileAccess
    gets: FileAccess
    limited_by: Side | None


class ToolCheck(BaseModel):
    """One tool the job names, its mode in the job and the mode it gets."""

    connection_id: uuid.UUID | None  # the MCP server; null for one of Invana's own tools
    tool: str
    job: Mode
    gets: Mode
    limited_by: Side | None


class CheckOut(BaseModel):
    """What ``agent`` gets at ``destination`` in ``graph``."""

    agent: str
    destination: str
    private: bool
    job: str | None  # the policy's name; null: the agent sees nothing
    cap: str | None  # null: nothing is sent there
    can_run: bool
    since: datetime | None  # the agent's first step there after its last step to an LLM provider it no longer uses
    last_refusal: LastRefusal | None  # the agent's latest refused step
    refused_runs_since: int  # runs with a refused step since then
    fields: list[FieldCheck]
    paths: list[PathCheck]
    tools: list[ToolCheck]
    raise_: Raise = Field(serialization_alias="raise")  # in every Graph, whichever is asked for


def covers(job: Policy | None, graph_id: uuid.UUID) -> bool:
    """Whether ``job`` has a model in the Graph ``graph_id``; the built-in policy covers every Graph."""
    return job is not None and (job.builtin or any(m.graph_id == graph_id for m in job.models))


async def _graphs(session: AsyncSession, principal: Principal, job: Policy | None, graph: Graph | None) -> list[Graph]:
    if graph is not None:
        return [graph]
    owned = await session.scalars(select(Graph).where(Graph.owner_id == principal.user_id).order_by(Graph.name))
    return [g for g in owned if covers(job, g.id)]


async def _reaches(
    session: AsyncSession, graphs: list[Graph], job: Policy | None, cap: Policy | None
) -> list[tuple[Graph, list[tuple[str, str]], Reach]]:
    """Per Graph, its properties as ``(Model.Type, property)`` and the ``Reach`` of this job and cap there."""
    out = []
    for g in graphs:
        models = await actives(session, g)
        props = [
            (f"{m.name}.{t.name}", p.name)
            for m, c in models
            for t in [*c.node_types, *c.edge_types]
            for p in t.properties
        ]
        reach = Reach(
            job=job,
            cap=cap,
            job_view=graph_view(job, g.id, models) if job else None,
            cap_view=graph_view(cap, g.id, models) if cap else None,
        )
        out.append((g, props, reach))
    return out


def _path(reach: Reach, connection_id: uuid.UUID, path: str) -> tuple[FileAccess, Side | None]:
    """What the agent gets of ``path``: Read and write when the job gives it, since a cap limits only reading."""
    r = reach.path(connection_id, path)
    if r.job is FileAccess.READ_WRITE:
        return FileAccess.READ_WRITE, None
    return r.access, r.limited_by  # type: ignore[return-value]


def _named_paths(*policies: Policy | None) -> list[tuple[uuid.UUID, str]]:
    found = {(c, path) for p in policies if p for c, rows in p.paths.items() for path, _ in rows}
    return sorted(found, key=lambda k: (str(k[0]), k[1]))


async def _policy(session: AsyncSession, policy_id: uuid.UUID | None) -> Policy | None:
    return await load_policy(session, policy_id) if policy_id else None


async def _own_agent(session: AsyncSession, principal: Principal, agent_id: uuid.UUID) -> Agent:
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise NotFound("No such agent.")
    return agent


async def check_access(
    session: AsyncSession, principal: Principal, *, agent_id: uuid.UUID, destination_id: uuid.UUID, graph: Graph | None
) -> CheckOut:
    """What the caller's agent gets at one of the caller's destinations, per field, path and tool; with no ``graph``,
    across every Graph its job has a model in."""
    agent = await _own_agent(session, principal, agent_id)
    destination = await get_connection(session, destination_id, principal.user_id)
    job = await _policy(session, await attached(session, agent_id=agent.id))
    cap = await _policy(session, await attached(session, connection_id=destination.id))
    graphs = await _graphs(session, principal, job, graph)
    used: dict[tuple[uuid.UUID, str], int] = {}
    if graphs:
        since = (utcnow() - USED_OVER).date()
        rows = await session.execute(
            select(StepField.graph_id, StepField.target, func.count(func.distinct(RunStep.session_id)))
            .join(RunStep, RunStep.id == StepField.step_id)
            .where(
                StepField.day >= since,
                StepField.graph_id.in_([g.id for g in graphs]),
                StepField.level.not_in((Level.SEALED, Level.HIDDEN)),
                RunStep.agent_id == agent.id,
                RunStep.connection_id == destination.id,
            )
            .group_by(StepField.graph_id, StepField.target)
        )
        used = {(g, t): int(n) for g, t, n in rows}
    fields = []
    for g, props, reach in await _reaches(session, graphs, job, cap):
        for type_name, prop in props:
            r = reach.field(type_name, prop)
            target = f"{type_name}.{prop}"
            fields.append(
                FieldCheck(
                    graph=g.name,
                    target=target,
                    job=r.job,  # type: ignore[arg-type]
                    cap=r.cap,  # type: ignore[arg-type]
                    gets=r.level,  # type: ignore[arg-type]
                    limited_by=r.limited_by,
                    used=used.get((g.id, target), 0),
                )
            )
    reach = Reach(job=job, cap=cap)
    paths = []
    for connection_id, path in _named_paths(job, cap):
        r = reach.path(connection_id, path)
        gets, limited_by = _path(reach, connection_id, path)
        paths.append(
            PathCheck(
                connection_id=connection_id,
                path=path,
                job=r.job,  # type: ignore[arg-type]
                cap=r.cap if r.cap is not None else FileAccess.NONE,  # type: ignore[arg-type]
                gets=gets,
                limited_by=limited_by,
            )
        )
    tools = []
    for connection_id, modes in job.tools.items() if job else []:
        server = await session.get(Connection, connection_id) if connection_id else None
        for tool in sorted(modes):
            in_settings = connection_id is None or bool(server and (server.tool_access or {}).get(tool, False))
            r = reach.tool(connection_id, tool, in_settings=in_settings)
            tools.append(
                ToolCheck(
                    connection_id=connection_id,
                    tool=tool,
                    job=modes[tool],
                    gets=r.mode or Mode.DENY,
                    limited_by=r.limited_by,
                )
            )
    sends_from = (await sends_since(session, agent, await llms_of(session, agent), [destination.id]))[0].since
    return CheckOut(
        agent=agent.name,
        destination=destination.name,
        private=await is_private(destination, await private_networks(session)),
        job=job.name if job else None,
        cap=cap.name if cap else None,
        can_run=job is not None and cap is not None,
        since=sends_from,
        last_refusal=await last_refusal(session, agent),
        refused_runs_since=await refused_runs_since(session, agent, sends_from),
        fields=fields,
        paths=paths,
        tools=tools,
        raise_=await raise_of(session, agent, job, cap, sends_from),
    )


class Place(BaseModel):
    """Where an agent sends: the LLM provider, Private or Cloud, the LLM and the provider's cap."""

    destination_id: uuid.UUID
    destination: str
    private: bool
    llm: str | None  # null: the person's default for it
    cap: str | None  # null: nothing is sent there


class FieldMove(BaseModel):
    """A field whose level changes with the move."""

    graph: str
    target: str  # Model.Type.field
    now: Level
    after: Level


class PathMove(BaseModel):
    """A path whose access changes with the move."""

    connection_id: uuid.UUID
    path: str
    now: FileAccess
    after: FileAccess


class MoveOut(BaseModel):
    """What sending an agent to another LLM changes: where it sends, and each field and path that changes."""

    now: Place | None  # null: it sends nowhere yet
    after: Place
    fields: list[FieldMove]
    paths: list[PathMove]
    fresh: bool  # saving the move needs a fresh sign-in: it has a job and the move adds a Cloud destination


async def move(
    session: AsyncSession, principal: Principal, *, agent_id: uuid.UUID, to_id: uuid.UUID, llm: str | None
) -> MoveOut:
    """What the caller's agent would get were its LLM ``llm`` of ``to_id``; no policy changes and nothing is saved."""
    agent = await _own_agent(session, principal, agent_id)
    to = await get_connection(session, to_id, principal.user_id)
    if destination_kind(to) != "llm":
        raise NotFound("No such LLM provider.")
    job = await _policy(session, await attached(session, agent_id=agent.id))
    networks = await private_networks(session)
    sends = await llms_of(session, agent)
    now_id = sends[0] if sends else None

    async def place(connection: Connection, name: str | None) -> tuple[Place, Policy | None]:
        cap = await _policy(session, await attached(session, connection_id=connection.id))
        return (
            Place(
                destination_id=connection.id,
                destination=connection.name,
                private=await is_private(connection, networks),
                llm=name,
                cap=cap.name if cap else None,
            ),
            cap,
        )

    now_connection = await session.get(Connection, now_id) if now_id else None
    now, cap_now = await place(now_connection, agent.llm) if now_connection else (None, None)
    after, cap_after = await place(to, llm)
    graphs = await _graphs(session, principal, job, None)
    fields = []
    for (g, props, r0), (_, _, r1) in zip(
        await _reaches(session, graphs, job, cap_now), await _reaches(session, graphs, job, cap_after), strict=True
    ):
        for type_name, prop in props:
            a, b = r0.field(type_name, prop).level, r1.field(type_name, prop).level
            if a != b:
                fields.append(FieldMove(graph=g.name, target=f"{type_name}.{prop}", now=a, after=b))  # type: ignore[arg-type]
    r0, r1 = Reach(job=job, cap=cap_now), Reach(job=job, cap=cap_after)
    paths = []
    for connection_id, path in _named_paths(job, cap_now, cap_after):
        a, b = _path(r0, connection_id, path)[0], _path(r1, connection_id, path)[0]
        if a != b:
            paths.append(PathMove(connection_id=connection_id, path=path, now=a, after=b))
    return MoveOut(
        now=now,
        after=after,
        fields=fields,
        paths=paths,
        fresh=job is not None and not after.private and to.id not in sends,
    )
