"""HTTP routes for the agent roster (docs/for-developers/modules/work/spec.md).

All under ``/api/v1/u/{username}/{graphSlug}/agents`` except the graph default,
which is a property of the graph and lives on its own path.

    GET    /                  roster (+ the graph's default_agent_id)
    POST   /                  author one
    GET    /{id}              detail
    PATCH  /{id}              update — bumps ``version``
    DELETE /{id}              hard delete, only if it never thought
    POST   /{id}/pause        no new thinkings; open tasks go blocked
    POST   /{id}/resume       back to active
    GET    /{id}/retire       what retiring would do — the confirm dialog's copy
    POST   /{id}/retire       retire; reassign or block the open tasks
    GET    /{id}/lineage      the lineage canvas: nodes + edges
    GET    /{id}/activity     everything this agent did, newest first
    POST   /default-agent     set the graph default
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents import services
from invana.apps.agents.models import AgentStatus
from invana.apps.agents.schemas import (
    AgentCreate,
    AgentLineageResponse,
    AgentListResponse,
    AgentRead,
    AgentUpdate,
    RetirePreview,
    RetireRequest,
)
from invana.apps.graphs.deps import require_graph_member, resolve_graph_by_username_slug
from invana.apps.graphs.models import Graph, GraphMember
from invana.core.auth.deps import get_current_user
from invana.core.auth.models import User
from invana.core.db import get_session
from invana.core.events.schemas import EventListResponse
from invana.core.events.store import EventFilter, EventStore

agents_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/agents", tags=["agents"])
atlas_agent_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}", tags=["agents"])


class DefaultAgentRequest(BaseModel):
    agent_id: str


@agents_router.get("", response_model=AgentListResponse)
async def list_agents(
    include_ephemeral: bool = Query(default=False, description="Spawned helpers are hidden by default."),
    include_retired: bool = Query(default=False),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> AgentListResponse:
    items = await services.list_agents(
        session, graph=graph, include_ephemeral=include_ephemeral, include_retired=include_retired
    )
    # The read seeds on first touch, so it commits.
    await session.commit()
    reads = [AgentRead.model_validate(a) for a in items]
    return AgentListResponse(items=reads, total=len(reads), default_agent_id=graph.default_agent_id)


@agents_router.post("", response_model=AgentRead, status_code=status.HTTP_201_CREATED)
async def create_agent(
    payload: AgentCreate,
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentRead:
    agent = await services.create_agent(session, graph=graph, payload=payload, actor=user)
    await session.commit()
    await session.refresh(agent)
    return AgentRead.model_validate(agent)


@agents_router.get("/{agent_id}", response_model=AgentRead)
async def get_agent(
    agent_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> AgentRead:
    agent = await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    return AgentRead.model_validate(agent)


@agents_router.patch("/{agent_id}", response_model=AgentRead)
async def update_agent(
    payload: AgentUpdate,
    agent_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentRead:
    agent = await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    agent = await services.update_agent(session, agent=agent, payload=payload, actor=user)
    await session.commit()
    await session.refresh(agent)
    return AgentRead.model_validate(agent)


@agents_router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(
    agent_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    agent = await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    await services.delete_agent(session, agent=agent, actor=user)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@agents_router.post("/{agent_id}/pause", response_model=AgentRead)
async def pause_agent(
    agent_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentRead:
    agent = await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    agent = await services.set_status(session, agent=agent, status=AgentStatus.paused, actor=user)
    await session.commit()
    await session.refresh(agent)
    return AgentRead.model_validate(agent)


@agents_router.post("/{agent_id}/resume", response_model=AgentRead)
async def resume_agent(
    agent_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentRead:
    agent = await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    agent = await services.set_status(session, agent=agent, status=AgentStatus.active, actor=user)
    await session.commit()
    await session.refresh(agent)
    return AgentRead.model_validate(agent)


@agents_router.get("/{agent_id}/retire", response_model=RetirePreview)
async def preview_retire(
    agent_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> RetirePreview:
    """What retiring would do. The confirm dialog **names the open tasks** —
    a count is not enough to decide with."""
    agent = await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    return await services.retire_preview(session, agent=agent)


@agents_router.post("/{agent_id}/retire", response_model=AgentRead)
async def retire_agent(
    payload: RetireRequest | None = None,
    agent_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentRead:
    agent = await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    payload = payload or RetireRequest()
    agent = await services.retire_agent(
        session,
        agent=agent,
        actor=user,
        reassign_to_kind=payload.reassign_to_kind,
        reassign_to_id=payload.reassign_to_id,
    )
    await session.commit()
    await session.refresh(agent)
    return AgentRead.model_validate(agent)


@agents_router.get("/{agent_id}/lineage", response_model=AgentLineageResponse)
async def agent_lineage(
    agent_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> AgentLineageResponse:
    agent = await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    return await services.lineage(session, agent=agent)


@agents_router.get("/{agent_id}/activity", response_model=EventListResponse)
async def agent_activity(
    agent_id: str = Path(...),
    cursor: str | None = Query(default=None),
    page_size: int = Query(default=50, ge=1, le=200),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> EventListResponse:
    """Everything this agent did, newest first — the flat feed filtered to one
    actor, which is the same rows the Events rail shows."""
    await services.get_or_404(session, agent_id=agent_id, graph_id=graph.id)
    return await EventStore().list_page(
        session,
        filters=EventFilter(graph_id=graph.id, actor_id=agent_id, actor_kind="agent"),
        cursor=cursor,
        page_size=page_size,
    )


@atlas_agent_router.post("/default-agent", response_model=AgentRead)
async def set_default_agent(
    payload: DefaultAgentRequest,
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentRead:
    agent = await services.get_or_404(session, agent_id=payload.agent_id, graph_id=graph.id)
    await services.set_default_agent(session, graph=graph, agent=agent, actor=user)
    await session.commit()
    await session.refresh(agent)
    return AgentRead.model_validate(agent)
