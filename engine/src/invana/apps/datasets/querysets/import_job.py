"""Queries against ``datasets`` and ``import_jobs``."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.datasets.models import Dataset, ImportJob


class ImportJobQuerySet:
    async def run_ids_for_graph(self, session: AsyncSession, *, graph_id: str) -> list[tuple[str, str]]:
        """``(job_id, run_id)`` for every load of this Graph that opened a run.

        The mapping the provenance restamp is built on
        (task-model-migration § 6.6). A job with no run cannot be remapped — it
        predates loads being runs at all — so it is left out here and counted as
        a stranded element by the caller rather than silently paired with
        nothing.
        """
        rows = (
            await session.execute(
                select(ImportJob.id, ImportJob.run_id)
                .join(Dataset, Dataset.id == ImportJob.dataset_id)
                .where(Dataset.graph_id == graph_id, ImportJob.run_id.isnot(None))
            )
        ).all()
        return [(job_id, run_id) for job_id, run_id in rows]
