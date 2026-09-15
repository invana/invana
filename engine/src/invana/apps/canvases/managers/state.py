"""Canvas version history (docs/for-developers/modules/explore/features/canvases.md).

Append-only: a state is written per turn and never edited. No audit event —
versions at that rate would flood the log, and the history *is* the record.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.canvases.models import Canvas, CanvasState, pack_json
from invana.apps.canvases.querysets import CanvasStateQuerySet
from invana.apps.canvases.schemas import CanvasStateCreate
from invana.apps.sessions.querysets import SessionMessageQuerySet
from invana.core.errors import NotFoundError
from invana.core.settings import settings


class CanvasStateManager:
    querysets = CanvasStateQuerySet()

    # Cross-app reach into `sessions`, to check a message id resolves.
    _messages = SessionMessageQuerySet()

    async def list_for_canvas(
        self,
        session: AsyncSession,
        *,
        canvas_id: str,
        limit: int,
        offset: int,
    ) -> tuple[list[CanvasState], int]:
        items = await self.querysets.list_for_canvas(session, canvas_id=canvas_id, limit=limit, offset=offset)
        total = await self.querysets.count_for_canvas(session, canvas_id=canvas_id)
        return items, total

    async def get(
        self,
        session: AsyncSession,
        *,
        state_id: str,
        canvas_id: str,
        graph_id: str,
    ) -> CanvasState:
        state = await self.querysets.get(session, state_id)
        if state is None or state.canvas_id != canvas_id or state.graph_id != graph_id:
            raise NotFoundError("Canvas state not found.")
        return state

    async def create(
        self,
        session: AsyncSession,
        *,
        canvas: Canvas,
        user_id: str,
        payload: CanvasStateCreate,
    ) -> CanvasState:
        """Append an immutable snapshot to the canvas' history.

        Provenance is best-effort: a ``message_id`` that does not resolve — a
        message in a private thread the caller cannot see, or a stale id — is
        **dropped, not fatal**. The state is still worth keeping.
        """
        message_id = payload.message_id
        if message_id is not None and await self._messages.get_message(session, message_id) is None:
            message_id = None

        state = CanvasState(
            canvas_id=canvas.id,
            graph_id=canvas.graph_id,
            created_by_id=user_id,
            message_id=message_id,
            kind=payload.kind,
            label=payload.label or "",
            snapshot_gz=pack_json(payload.snapshot),
            source_query=payload.source_query,
            styling=payload.styling or {},
            settings=payload.settings or {},
            banner=payload.banner,
            node_count=payload.node_count,
            edge_count=payload.edge_count,
        )
        await self.querysets.add(session, state)
        # Retention: keep only the newest N per canvas so keep-all growth is
        # bounded. INVANA_CANVAS_HISTORY_LIMIT, 0 = keep all.
        await self.querysets.prune_for_canvas(session, canvas_id=canvas.id, keep=settings.canvas_history_limit)
        return state
