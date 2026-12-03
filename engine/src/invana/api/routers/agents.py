"""``/api/agents``: a person's agents and every run they made.

An agent is instructions, an LLM and limits; what it may see is its job, a policy attached in Access. Every route
is the caller's own: another person's agent or run is ``not_found``, a platform admin included. **Run it** answers
as an assistant turn's stream, and is refused ``agent.no_job`` while the agent has no job.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep, call_record
from invana.api.routers.assistant import _sse
from invana.backend.ai.agents import (
    AgentIn,
    AgentOut,
    RunDetail,
    RunPage,
    RunStatus,
    delete_agent,
    get_agent,
    get_run,
    list_agents,
    list_runs,
    save_agent,
    start_run,
)
from invana.backend.ai.runtime import Context, begin, run
from invana.backend.graphs.graphs import get_graph
from invana.backend.policies.overview import LlmChoice, agent_llms

router = APIRouter(prefix="/api/agents", tags=["agents"])

RUN_IT = "Do the job your instructions describe."  # the question when a run is given no task


class RunIn(BaseModel):
    """Where to run the agent, and what to do there; no task runs its instructions as they are."""

    graph: str
    task: str | None = Field(default=None, max_length=4_000)


@router.get("")
async def agents(principal: CurrentPrincipal, database: DatabaseDep) -> list[AgentOut]:
    """The caller's agents, the Assistant first, each with its job, LLM and runs in 30 days."""
    async with database.session() as session:
        return await list_agents(session, principal)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(body: AgentIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> AgentOut:
    """Make an agent; it sees nothing until a policy is attached as its job."""
    async with database.session() as session:
        return await save_agent(session, request.app.state.connector_pool, principal, body)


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
    source: Literal["run_it", "conversation"] | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> RunPage:
    """The caller's runs, newest first, filtered by agent, status (``refused``: a step was refused) and source."""
    async with database.session() as session:
        return await list_runs(
            session, principal, agent_id=agent, status=status, source=source, offset=offset, limit=limit
        )


@router.get("/runs/{run_id}")
async def one_run(run_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> RunDetail:
    """One run with every step the gateway wrote."""
    async with database.session() as session:
        return await get_run(session, principal, run_id)


@router.get("/{agent_id}")
async def one(agent_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> AgentOut:
    """One of the caller's agents."""
    async with database.session() as session:
        return await get_agent(session, principal, agent_id)


@router.get("/{agent_id}/llms")
async def agent_llm_choices(
    agent_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> list[LlmChoice]:
    """Each LLM the agent may run on, its cap, and what the agent would get there under its job."""
    async with database.session() as session:
        return await agent_llms(session, request.app.state.connector_pool, principal, agent_id)


@router.put("/{agent_id}")
async def save(
    agent_id: uuid.UUID, body: AgentIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> AgentOut:
    """Save an agent's name, instructions, LLM and limits."""
    async with database.session() as session:
        return await save_agent(session, request.app.state.connector_pool, principal, body, agent_id)


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(agent_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> None:
    """Delete an agent; its runs stay and read "agent deleted". The Assistant cannot be deleted."""
    async with database.session() as session:
        await delete_agent(session, principal, agent_id)


@router.post(
    "/{agent_id}/run",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "step, block, done or error events"}},
)
async def run_it(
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
