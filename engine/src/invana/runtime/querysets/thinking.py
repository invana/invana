"""Queries against ``thinkings`` — one run of an agent's thought."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.runtime.models import Thinking, ThinkingStatus


class ThinkingQuerySet:
    async def get(self, session: AsyncSession, thinking_id: str) -> Thinking | None:
        return await session.get(Thinking, thinking_id)

    async def for_task(self, session: AsyncSession, *, task_id: str) -> list[Thinking]:
        stmt = select(Thinking).where(Thinking.task_id == task_id).order_by(Thinking.queued_at)
        return list((await session.execute(stmt)).scalars().all())

    async def ids_for_task(self, session: AsyncSession, *, task_id: str) -> list[str]:
        stmt = select(Thinking.id).where(Thinking.task_id == task_id).order_by(Thinking.queued_at)
        return list((await session.execute(stmt)).scalars().all())

    async def for_graph(self, session: AsyncSession, *, graph_id: str, limit: int) -> list[Thinking]:
        stmt = select(Thinking).where(Thinking.graph_id == graph_id).order_by(Thinking.queued_at.desc()).limit(limit)
        return list((await session.execute(stmt)).scalars().all())

    async def running_for_graph(self, session: AsyncSession, *, graph_id: str) -> list[Thinking]:
        """Queued or running — what the concurrency policy counts against."""
        stmt = select(Thinking).where(
            Thinking.graph_id == graph_id,
            Thinking.status.in_([ThinkingStatus.queued.value, ThinkingStatus.running.value]),
        )
        return list((await session.execute(stmt)).scalars().all())

    async def add(self, session: AsyncSession, thinking: Thinking) -> Thinking:
        session.add(thinking)
        await session.flush()
        return thinking
