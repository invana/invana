"""``/api/agents``: a person's agents and every run they made.

An agent is instructions, skills, an LLM and limits; what it may see is its job, a policy attached in Access, and
what it is offered is its skills' tools (``skills`` lists them). Every person has four built-ins, which cannot be
deleted. Every route
is the caller's own: another person's agent or run is ``not_found``, a platform admin included. **Run it** answers
as an assistant turn's stream, and is refused ``agent.no_job`` while the agent has no job.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep, SettingsDep, call_record
from invana.api.routers.assistant import _sse
from invana.backend.ai.agents import (
    AgentCounts,
    AgentIn,
    AgentOut,
    RunDetail,
    RunPage,
    RunSource,
    RunStatus,
    agent_counts,
    delete_agent,
    get_agent,
    get_run,
    list_agents,
    list_runs,
    save_agent,
    start_run,
    stop_run,
)
from invana.backend.ai.runtime import Context, begin, run
from invana.backend.ai.tools.registry import SkillOut, list_skills
from invana.backend.graphs.graphs import get_graph
from invana.backend.policies.overview import AgentDestination, LlmChoice, agent_destinations, agent_llms

router = APIRouter(prefix="/api/agents", tags=["agents"])

RUN_IT = "Do the job your instructions describe."  # the question when a run is given no task


class RunIn(BaseModel):
    """Where to run the agent, and what to do there; no task runs its instructions as they are."""

    graph: str
    task: str | None = Field(default=None, max_length=4_000)


@router.get("")
async def agents(
    principal: CurrentPrincipal, database: DatabaseDep, settings: SettingsDep, since: datetime | None = None
) -> list[AgentOut]:
    """The caller's agents, the built-ins first, each with its job, LLM, runs in 30 days and runs from ``since``
    (Studio sends the start of the person's today)."""
    async with database.session() as session:
        return await list_agents(session, principal, settings, since=since)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(
    body: AgentIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep, settings: SettingsDep
) -> AgentOut:
    """Make an agent; it sees nothing until a policy is attached as its job."""
    async with database.session() as session:
        return await save_agent(session, request.app.state.connector_pool, principal, settings, body)


@router.get("/counts")
async def counts(principal: CurrentPrincipal, database: DatabaseDep) -> AgentCounts:
    """How many agents the caller has: built in, and their own."""
    async with database.session() as session:
        return await agent_counts(session, principal)


@router.get("/skills")
async def skills(_: CurrentPrincipal) -> list[SkillOut]:
    """Every skill an agent may hold, with its tools and the proposal kinds its ``propose`` may write."""
    return list_skills()


@router.get("/llms")
async def llms(request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> list[LlmChoice]:
    """Each LLM the caller may pick for a new agent, with its cap: the most that may be sent there."""
    async with database.session() as session:
        return await agent_llms(session, request.app.state.connector_pool, principal)


@router.get("/runs")
async def runs(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    agent: uuid.UUID | None = None,
    status: RunStatus | None = None,
    source: RunSource | None = None,
    since: datetime | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> RunPage:
    """The caller's runs, newest first, filtered by agent, status (``refused``: a step was refused; ``waiting``: its
    turn waits for a tool request to be decided), source and start (``since``)."""
    async with database.session() as session:
        return await list_runs(
            session, principal, agent_id=agent, status=status, source=source, since=since, offset=offset, limit=limit
        )


@router.get("/runs/{run_id}")
async def one_run(run_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> RunDetail:
    """One run with every step the gateway wrote."""
    async with database.session() as session:
        return await get_run(session, principal, run_id)


@router.post("/runs/{run_id}/stop", status_code=status.HTTP_204_NO_CONTENT)
async def stop(run_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> None:
    """Stop the run's running turn; it ends before its next step, and what it read is kept."""
    async with database.session() as session:
        await stop_run(session, principal, run_id)


@router.get("/{agent_id}")
async def one(
    agent_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep, settings: SettingsDep
) -> AgentOut:
    """One of the caller's agents."""
    async with database.session() as session:
        return await get_agent(session, principal, settings, agent_id)


@router.get("/{agent_id}/destinations")
async def destinations(
    agent_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep
) -> list[AgentDestination]:
    """Every place the agent sends (its LLM, its fallback, the MCP servers its job names), each with its cap, since
    when it sends there and what the agent gets."""
    async with database.session() as session:
        return await agent_destinations(session, principal, agent_id)


@router.get("/{agent_id}/llms")
async def agent_llm_choices(
    agent_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> list[LlmChoice]:
    """Each LLM the agent may run on, its cap, and what the agent would get there under its job."""
    async with database.session() as session:
        return await agent_llms(session, request.app.state.connector_pool, principal, agent_id)


@router.put("/{agent_id}")
async def save(
    agent_id: uuid.UUID,
    body: AgentIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    settings: SettingsDep,
) -> AgentOut:
    """Save an agent's name, instructions, LLM and limits."""
    async with database.session() as session:
        return await save_agent(session, request.app.state.connector_pool, principal, settings, body, agent_id)


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(agent_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> None:
    """Delete an agent; its runs stay and read "agent deleted". A built-in cannot be deleted."""
    async with database.session() as session:
        await delete_agent(session, principal, agent_id)


@router.post(
    "/{agent_id}/run",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "step, block, request, done or error"}},
)
async def run_agent(
    agent_id: uuid.UUID, body: RunIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> StreamingResponse:
    """Run the agent in a Graph; the answer streams as an assistant turn's does."""
    state = request.app.state
    async with database.session() as session:
        graph = await get_graph(session, body.graph, principal.user_id)
        run_id = await start_run(session, state.connector_pool, principal, agent_id, graph, call_record(request))
    ctx = Context(database, state.connector_pool, state.settings, principal, call_record(request), graph)
    begun = await begin(ctx, run_id, body.task or RUN_IT, [], None)
    return StreamingResponse(
        _sse(run(ctx, begun)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
