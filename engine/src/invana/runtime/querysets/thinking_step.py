"""Queries against ``thinking_steps``."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.runtime.models import Thinking, ThinkingStep


class ThinkingStepQuerySet:
    async def recent_for_graph(self, session: AsyncSession, *, graph_id: str, limit: int) -> list[ThinkingStep]:
        """Newest finished steps in one Graph; unfinished ones sort last."""
        stmt = (
            select(ThinkingStep)
            .join(Thinking, Thinking.id == ThinkingStep.thinking_id)
            .where(Thinking.graph_id == graph_id)
            .order_by(ThinkingStep.finished_at.desc().nullslast())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())
