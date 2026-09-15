"""Paths for graph-scoped Explorer Canvases, all under
``/api/v1/u/{username}/{graphSlug}/canvases``.

Defines no function (migration-plan §4) — path to view, nothing else.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from invana.apps.canvases.schemas import (
    CanvasDetail,
    CanvasListResponse,
    CanvasStateDetail,
    CanvasStateListResponse,
)
from invana.server.canvases import views

canvases_router = APIRouter(
    prefix="/api/v1/u/{username}/{graphSlug}/canvases",
    tags=["canvases"],
)

canvases_router.get("", response_model=CanvasListResponse)(views.list_canvases)
canvases_router.post("", response_model=CanvasDetail, status_code=status.HTTP_201_CREATED)(views.create_canvas)
canvases_router.get("/{canvas_id}", response_model=CanvasDetail)(views.get_canvas)
canvases_router.patch("/{canvas_id}", response_model=CanvasDetail)(views.update_canvas)
canvases_router.delete("/{canvas_id}", status_code=status.HTTP_204_NO_CONTENT)(views.delete_canvas)

# ── Version history ──────────────────────────────────────────────────────────
canvases_router.get("/{canvas_id}/states", response_model=CanvasStateListResponse)(views.list_canvas_states)
canvases_router.post("/{canvas_id}/states", response_model=CanvasStateDetail, status_code=status.HTTP_201_CREATED)(
    views.create_canvas_state
)
canvases_router.get("/{canvas_id}/states/{state_id}", response_model=CanvasStateDetail)(views.get_canvas_state)
