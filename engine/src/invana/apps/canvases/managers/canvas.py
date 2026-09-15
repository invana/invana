"""Canvas rules (docs/for-developers/modules/explore/features/canvases.md).

Canvases are **shared graph-wide** — ``get`` enforces graph scope only, never
creator — but each is created from, and backed 1:1 by, a session the creator
owns. Those two sentences are the whole access model.

No ``fastapi``, no ``select()``, no ``commit()`` (migration-plan §4.1).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.canvases.models import Canvas
from invana.apps.canvases.querysets import CanvasQuerySet
from invana.apps.canvases.schemas import CanvasCreate, CanvasUpdate
from invana.apps.sessions.querysets import SessionMessageQuerySet, SessionQuerySet
from invana.core.errors import ConflictError, NotFoundError
from invana.core.events import actions
from invana.core.events.services import current_trace_id, emit_event


class CanvasManager:
    querysets = CanvasQuerySet()

    # Cross-app reach into `sessions`, for the two facts a canvas needs: the
    # session it snapshots, and that session's last query.
    _sessions = SessionQuerySet()
    _messages = SessionMessageQuerySet()

    async def list_for_graph(
        self,
        session: AsyncSession,
        *,
        graph_id: str,
        limit: int,
        offset: int,
        sort: str = "updated",
        include_archived: bool = False,
    ) -> tuple[list[Canvas], int]:
        items = await self.querysets.list_for_graph(
            session,
            graph_id=graph_id,
            limit=limit,
            offset=offset,
            sort=sort,
            include_archived=include_archived,
        )
        total = await self.querysets.count_for_graph(session, graph_id=graph_id, include_archived=include_archived)
        return items, total

    async def get(self, session: AsyncSession, *, canvas_id: str, graph_id: str) -> Canvas:
        canvas = await self.querysets.get(session, canvas_id)
        if canvas is None or canvas.graph_id != graph_id:
            raise NotFoundError("Canvas not found.")
        return canvas

    async def create(
        self,
        session: AsyncSession,
        *,
        graph_id: str,
        user_id: str,
        payload: CanvasCreate,
    ) -> Canvas:
        sess = await self._backing_session(session, session_id=payload.session_id, graph_id=graph_id, user_id=user_id)
        if await self.querysets.get_by_session(session, sess.id) is not None:
            raise ConflictError("This session already has a canvas.")

        canvas = Canvas(
            session_id=sess.id,
            graph_id=graph_id,
            created_by_id=user_id,
            title=(payload.title or sess.title or "Untitled canvas"),
            instructions=payload.instructions or "",
            snapshot=payload.snapshot or {},
            source_query=payload.source_query or await self._latest_source_query(session, session_id=sess.id),
            view_state=payload.view_state or {},
            filters=payload.filters or {},
            positions=payload.positions or {},
            settings=payload.settings or {},
            styling=payload.styling or {},
        )
        await self.querysets.add(session, canvas)
        await emit_event(
            session,
            action=actions.CANVAS_CREATE,
            target_kind=actions.TARGET_CANVAS,
            target_id=canvas.id,
            graph_id=graph_id,
            actor_id=user_id,
            details={"session_id": sess.id, "title": canvas.title},
            trace_id=current_trace_id(),
        )
        return canvas

    async def update(
        self,
        session: AsyncSession,
        *,
        canvas: Canvas,
        payload: CanvasUpdate,
        actor_id: str,
    ) -> Canvas:
        """Apply a partial update — only the fields present in the payload."""
        changes = payload.model_dump(exclude_unset=True)
        for field, value in changes.items():
            setattr(canvas, field, value)
        await session.flush()
        await emit_event(
            session,
            action=actions.CANVAS_UPDATE,
            target_kind=actions.TARGET_CANVAS,
            target_id=canvas.id,
            graph_id=canvas.graph_id,
            actor_id=actor_id,
            # Not the render blobs — just which fields moved.
            details={"fields": sorted(changes.keys())},
            trace_id=current_trace_id(),
        )
        return canvas

    async def delete(self, session: AsyncSession, *, canvas: Canvas, actor_id: str) -> None:
        canvas_id, graph_id = canvas.id, canvas.graph_id
        await self.querysets.delete(session, canvas)
        await emit_event(
            session,
            action=actions.CANVAS_DELETE,
            target_kind=actions.TARGET_CANVAS,
            target_id=canvas_id,
            graph_id=graph_id,
            actor_id=actor_id,
            details={},
            trace_id=current_trace_id(),
        )

    async def _backing_session(self, session: AsyncSession, *, session_id: str, graph_id: str, user_id: str):
        """The session a new canvas snapshots.

        Three conditions, and they are the canvas rule rather than the session
        rule: it must exist, be in this Graph, and **belong to the caller** —
        sessions are private, so you can only snapshot your own.
        """
        sess = await self._sessions.get(session, session_id)
        if sess is None or sess.graph_id != graph_id or sess.created_by_id != user_id:
            raise NotFoundError("Session not found.")
        return sess

    async def _latest_source_query(self, session: AsyncSession, *, session_id: str) -> str | None:
        """The most recent message's ``source_query`` in the backing session."""
        messages = await self._messages.list_messages(session, session_id=session_id)
        for msg in reversed(messages):
            if msg.source_query:
                return msg.source_query
        return None
