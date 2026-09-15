"""Queries against ``workflows``."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.workflows.models import Workflow


class WorkflowQuerySet:
    async def get(self, session: AsyncSession, workflow_id: str) -> Workflow | None:
        return await session.get(Workflow, workflow_id)

    async def list_for_graph(self, session: AsyncSession, *, graph_id: str) -> list[Workflow]:
        stmt = select(Workflow).where(Workflow.graph_id == graph_id).order_by(Workflow.key, Workflow.version.desc())
        return list((await session.execute(stmt)).scalars().all())

    async def find_by_key(
        self, session: AsyncSession, *, graph_id: str, key: str, version: int | None
    ) -> Workflow | None:
        """The named version, or the newest when ``version`` is ``None``."""
        stmt = select(Workflow).where(Workflow.graph_id == graph_id, Workflow.key == key)
        if version is not None:
            stmt = stmt.where(Workflow.version == version)
        return (await session.execute(stmt.order_by(Workflow.version.desc()))).scalars().first()

    async def key_versions(self, session: AsyncSession, *, graph_id: str) -> set[tuple[str, int]]:
        stmt = select(Workflow.key, Workflow.version).where(Workflow.graph_id == graph_id)
        return {(key, version) for key, version in (await session.execute(stmt)).all()}

    async def latest_version(self, session: AsyncSession, *, graph_id: str, key: str) -> int | None:
        stmt = (
            select(Workflow.version)
            .where(Workflow.graph_id == graph_id, Workflow.key == key)
            .order_by(Workflow.version.desc())
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def add(self, session: AsyncSession, workflow: Workflow) -> Workflow:
        session.add(workflow)
        await session.flush()
        return workflow
