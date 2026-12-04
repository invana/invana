"""Check access: what one agent gets where it sends, and which side limited each field, path and tool.

The answer is the compiled policy read for every property of the Graph's published models, every path and tool the
job or the cap names, beside what the agent's runs were sent there in the last 30 days (``step_fields_daily``), so
a field allowed and never used is access to take back::

    out = await check_access(session, principal, agent_id=agent.id, destination_id=provider.id, graph=graph)
    out.can_run                    # False: no job, or no cap where it sends
    out.fields[0].limited_by       # "cap": the destination's cap is what holds this field down
    out.since, out.refused_runs_since  # the banner: since when it sends there, and the runs refused since
"""

import uuid
from datetime import datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai.agents import Agent
from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.core.db import utcnow
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.store import actives
from invana.backend.policies.compiled import Side, compile_reach
from invana.backend.policies.destinations import is_private, private_networks
from invana.backend.policies.models import FileAccess, Level, StepFieldDaily
from invana.backend.policies.overview import LastRefusal, last_refusal, llms_of, refused_runs_since, sends_since

USED_OVER = timedelta(days=30)


class FieldCheck(BaseModel):
    """One field: the job's level, the cap's, what the agent gets, who limited it, and its use in 30 days."""

    target: str  # Model.Type.field
    job: Level
    cap: Level
    gets: Level
    limited_by: Side | None
    used: int  # steps that carried it here in 30 days


class PathCheck(BaseModel):
    """One path the job or the cap names."""

    connection_id: uuid.UUID
    path: str
    job: FileAccess
    cap: FileAccess
    gets: FileAccess
    limited_by: Side | None


class ToolCheck(BaseModel):
    """One tool the job names."""

    connection_id: uuid.UUID
    tool: str
    job: bool
    gets: bool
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


async def check_access(
    session: AsyncSession, principal: Principal, *, agent_id: uuid.UUID, destination_id: uuid.UUID, graph: Graph | None
) -> CheckOut:
    """What the caller's agent gets at one of the caller's destinations, per field, path and tool."""
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise NotFound("No such agent.")
    destination = await get_connection(session, destination_id, principal.user_id)
    reach = await compile_reach(session, agent_id=agent.id, destination=destination, graph=graph)
    used: dict[str, int] = {}
    if graph is not None:
        since = (utcnow() - USED_OVER).date()
        rows = await session.execute(
            select(StepFieldDaily.target, func.sum(StepFieldDaily.steps))
            .where(
                StepFieldDaily.agent_id == agent.id,
                StepFieldDaily.connection_id == destination.id,
                StepFieldDaily.graph_id == graph.id,
                StepFieldDaily.day >= since,
            )
            .group_by(StepFieldDaily.target)
        )
        used = {t: int(n) for t, n in rows}
    fields = []
    if graph is not None:
        for model, content in await actives(session, graph):
            for t in [*content.node_types, *content.edge_types]:
                for p in t.properties:
                    r = reach.field(f"{model.name}.{t.name}", p.name)
                    target = f"{model.name}.{t.name}.{p.name}"
                    fields.append(
                        FieldCheck(
                            target=target,
                            job=r.job,  # type: ignore[arg-type]
                            cap=r.cap,  # type: ignore[arg-type]
                            gets=r.level,  # type: ignore[arg-type]
                            limited_by=r.limited_by,
                            used=used.get(target, 0),
                        )
                    )
    named_paths = {
        (c, path) for side in (reach.job, reach.cap) if side for c, rows in side.paths.items() for path, _ in rows
    }
    paths = []
    for connection_id, path in sorted(named_paths, key=lambda k: (str(k[0]), k[1])):
        r = reach.path(connection_id, path)
        paths.append(
            PathCheck(
                connection_id=connection_id,
                path=path,
                job=r.job,  # type: ignore[arg-type]
                cap=r.cap if r.cap is not None else FileAccess.NONE,  # type: ignore[arg-type]
                gets=r.access,  # type: ignore[arg-type]
                limited_by=r.limited_by,
            )
        )
    tools = []
    for connection_id, switches in reach.job.tools.items() if reach.job else []:
        server = await session.get(Connection, connection_id)
        for tool in sorted(switches):
            in_settings = bool((server.tool_access or {}).get(tool, False)) if server else False
            r = reach.tool(connection_id, tool, in_settings=in_settings)
            tools.append(
                ToolCheck(
                    connection_id=connection_id, tool=tool, job=bool(r.job), gets=bool(r.on), limited_by=r.limited_by
                )
            )
    sends_from = (await sends_since(session, agent, await llms_of(session, agent), [destination.id]))[0].since
    return CheckOut(
        agent=agent.name,
        destination=destination.name,
        private=await is_private(destination, await private_networks(session)),
        job=reach.job.name if reach.job else None,
        cap=reach.cap.name if reach.cap else None,
        can_run=reach.job is not None and reach.cap is not None,
        since=sends_from,
        last_refusal=await last_refusal(session, agent),
        refused_runs_since=await refused_runs_since(session, agent, sends_from),
        fields=fields,
        paths=paths,
        tools=tools,
    )
