"""Queries against ``datasets``."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.datasets.models import Dataset


class DatasetQuerySet:
    async def get(self, session: AsyncSession, dataset_id: str) -> Dataset | None:
        return await session.get(Dataset, dataset_id)

    async def get_by_name(self, session: AsyncSession, *, graph_id: str, name: str) -> Dataset | None:
        """A dataset is named once per Graph (`uq_dataset_graph_name`), which is
        what makes a re-import of the same source update it rather than add one
        (BD17)."""
        stmt = select(Dataset).where(Dataset.graph_id == graph_id, Dataset.name == name)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_for_graph(self, session: AsyncSession, *, graph_id: str) -> list[Dataset]:
        stmt = select(Dataset).where(Dataset.graph_id == graph_id).order_by(Dataset.name)
        return list((await session.execute(stmt)).scalars().all())

    async def add(self, session: AsyncSession, dataset: Dataset) -> Dataset:
        session.add(dataset)
        await session.flush()
        return dataset

    async def model_ids_for_graph(self, session: AsyncSession, *, graph_id: str) -> list[tuple[str, str]]:
        """``(dataset_id, model_id)`` for every source of this Graph that names a model.

        The mapping the provenance restamp is built on (task-model-migration
        § 6.7). A source with no model cannot be remapped — the fast path used
        to make those (BD19) — so it is left out here and counted as a stranded
        element by the caller rather than silently paired with nothing.
        """
        stmt = select(Dataset.id, Dataset.model_id).where(Dataset.graph_id == graph_id, Dataset.model_id.isnot(None))
        return [(d, m) for d, m in (await session.execute(stmt)).all()]
