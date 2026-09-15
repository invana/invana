"""HTTP views for Explorer Canvases.

Canvases are **shared across every graph member** — contrast sessions, which are
private. The views gate on ``require_graph_member`` only and never filter by
creator; each canvas is backed 1:1 by a session the creator owns.

Parse, call one manager, serialise (migration-plan §4.1).
"""

from __future__ import annotations

from typing import Literal

from fastapi import Depends, Path, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.canvases.managers import CanvasManager, CanvasStateManager
from invana.apps.canvases.schemas import (
    CanvasCreate,
    CanvasDetail,
    CanvasListResponse,
    CanvasStateCreate,
    CanvasStateDetail,
    CanvasStateListResponse,
    CanvasStateSummary,
    CanvasSummary,
    CanvasUpdate,
)
from invana.apps.graphs.models import Graph, GraphMember
from invana.core.auth.deps import get_current_user
from invana.core.auth.models import User
from invana.core.db import get_session
from invana.server.graphs.deps import require_graph_member, resolve_graph_by_username_slug

canvases = CanvasManager()
states = CanvasStateManager()


async def list_canvases(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    sort: Literal["updated", "created"] = Query(default="updated"),
    include_archived: bool = Query(default=False),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> CanvasListResponse:
    items, total = await canvases.list_for_graph(
        session,
        graph_id=graph.id,
        limit=limit,
        offset=offset,
        sort=sort,
        include_archived=include_archived,
    )
    return CanvasListResponse(items=[CanvasSummary.model_validate(c) for c in items], total=total)


async def create_canvas(
    payload: CanvasCreate,
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CanvasDetail:
    canvas = await canvases.create(session, graph_id=graph.id, user_id=user.id, payload=payload)
    return CanvasDetail.model_validate(canvas)


async def get_canvas(
    canvas_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> CanvasDetail:
    canvas = await canvases.get(session, canvas_id=canvas_id, graph_id=graph.id)
    return CanvasDetail.model_validate(canvas)


async def update_canvas(
    payload: CanvasUpdate,
    canvas_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CanvasDetail:
    canvas = await canvases.get(session, canvas_id=canvas_id, graph_id=graph.id)
    await canvases.update(session, canvas=canvas, payload=payload, actor_id=user.id)
    return CanvasDetail.model_validate(canvas)


async def delete_canvas(
    canvas_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    canvas = await canvases.get(session, canvas_id=canvas_id, graph_id=graph.id)
    await canvases.delete(session, canvas=canvas, actor_id=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def list_canvas_states(
    canvas_id: str = Path(...),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> CanvasStateListResponse:
    # Confirm the canvas is in this graph before listing its history.
    await canvases.get(session, canvas_id=canvas_id, graph_id=graph.id)
    items, total = await states.list_for_canvas(session, canvas_id=canvas_id, limit=limit, offset=offset)
    return CanvasStateListResponse(
        items=[CanvasStateSummary.model_validate(v) for v in items],
        total=total,
    )


async def create_canvas_state(
    payload: CanvasStateCreate,
    canvas_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CanvasStateDetail:
    canvas = await canvases.get(session, canvas_id=canvas_id, graph_id=graph.id)
    state = await states.create(session, canvas=canvas, user_id=user.id, payload=payload)
    return CanvasStateDetail.model_validate(state)


async def get_canvas_state(
    canvas_id: str = Path(...),
    state_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> CanvasStateDetail:
    state = await states.get(session, state_id=state_id, canvas_id=canvas_id, graph_id=graph.id)
    return CanvasStateDetail.model_validate(state)
