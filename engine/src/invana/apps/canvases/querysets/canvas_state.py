"""Queries against the append-only ``canvas_states`` history."""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.canvases.models import CanvasState


class CanvasStateQuerySet:
    async def list_for_canvas(
        self,
        session: AsyncSession,
        *,
        canvas_id: str,
        limit: int,
        offset: int,
    ) -> list[CanvasState]:
        # Newest first — the timeline reads top-down from the latest state.
        stmt = (
            select(CanvasState)
            .where(CanvasState.canvas_id == canvas_id)
            .order_by(CanvasState.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def count_for_canvas(self, session: AsyncSession, *, canvas_id: str) -> int:
        stmt = select(func.count()).select_from(CanvasState).where(CanvasState.canvas_id == canvas_id)
        return int((await session.execute(stmt)).scalar_one())

    async def get(self, session: AsyncSession, state_id: str) -> CanvasState | None:
        return (await session.execute(select(CanvasState).where(CanvasState.id == state_id))).scalar_one_or_none()

    async def add(self, session: AsyncSession, obj: CanvasState) -> None:
        session.add(obj)
        await session.flush()

    async def prune_for_canvas(self, session: AsyncSession, *, canvas_id: str, keep: int) -> int:
        """Delete all but the newest ``keep`` states of a canvas
        (docs/for-developers/modules/explore/features/canvases.md retention).

        A no-op when ``keep`` <= 0 (keep-all). Returns the number deleted.
        """
        if keep <= 0:
            return 0
        # Ids to keep: the newest `keep` by created_at (id as a stable tiebreak).
        keep_ids = (
            select(CanvasState.id)
            .where(CanvasState.canvas_id == canvas_id)
            .order_by(CanvasState.created_at.desc(), CanvasState.id.desc())
            .limit(keep)
        )
        result = await session.execute(
            delete(CanvasState)
            .where(
                CanvasState.canvas_id == canvas_id,
                CanvasState.id.not_in(keep_ids),
            )
            # Fire-and-forget bulk delete — don't try to sync in-memory ORM state
            # (the subquery criteria isn't Python-evaluable anyway).
            .execution_options(synchronize_session=False)
        )
        return int(result.rowcount or 0)
