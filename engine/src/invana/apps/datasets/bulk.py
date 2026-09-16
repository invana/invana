"""`invana loader` in the journal (inspect-what-landed.md IW11).

The fast path bulk-loads CSV straight through the connector: no per-record
validation, no report, no provenance, and no thinking. What it *is* is a run
somebody triggered that changed the graph — so it belongs in the journal, marked
`bulk`, rather than landing silently and leaving a person staring at an empty
panel wondering where their fifty thousand nodes went.

What the row cannot claim is an audit. `kind = "bulk"` is what the journal reads
to say so: no steps, no rejection report, and the counts are the loader's own.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy import select

from invana.apps.datasets.importer import group_report
from invana.apps.datasets.models import Dataset, ImportJob

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# How many of the loader's error lines the run keeps. The report groups them all;
# the log is a transcript, and a transcript nobody can scroll is not one.
_MAX_LOG_ERRORS = 50


class LoadStats(Protocol):
    """What `CSVLoader` hands back — read structurally so this module stays free
    of the loader's imports."""

    vertices_created: int
    edges_created: int
    vertices_failed: int
    edges_failed: int
    vertices_by_label: dict[str, int]
    edges_by_label: dict[str, int]
    errors: list[str]
    duration_seconds: float


def _log(lines: list[dict], level: str, stage: str, message: str) -> None:
    # `invana loader` walks no plan, so it has no Tasks and no Gantt to narrow:
    # every line is run level, and `task_key` is null for all of them (BD11).
    lines.append(
        {
            "ts": datetime.now(UTC).isoformat(),
            "level": level,
            "stage": stage,
            "task_key": None,
            "message": message,
        }
    )


async def record_bulk_load(
    session: AsyncSession,
    *,
    graph_id: str,
    name: str,
    source: str,
    stats: LoadStats,
    actor_id: str | None = None,
    actor_label: str | None = None,
    invocation: str | None = None,
) -> ImportJob:
    """Write one `invana loader` run into *graph_id*'s journal.

    The dataset is created on first sight and reused after — a folder loaded
    twice is one dataset with two runs, the same way an import is.
    """
    dataset = (
        await session.execute(select(Dataset).where(Dataset.graph_id == graph_id, Dataset.name == name))
    ).scalar_one_or_none()
    if dataset is None:
        dataset = Dataset(
            graph_id=graph_id,
            name=name,
            storage_uri=source,
            # No model: the fast path validates against nothing, and a model id
            # here would claim otherwise (LD1).
            model_id=None,
            created_by_id=actor_id,
        )
        session.add(dataset)
        await session.flush()

    written = stats.vertices_created + stats.edges_created
    failed = stats.vertices_failed + stats.edges_failed
    errors: list[dict[str, Any]] = [{"file": "?", "message": message} for message in stats.errors]

    lines: list[dict] = []
    _log(lines, "info", "bulk", f"invana loader {source} — no validation, no provenance")
    for label, count in stats.vertices_by_label.items():
        _log(lines, "info", "write", f"{count} {label} vertices")
    for label, count in stats.edges_by_label.items():
        _log(lines, "info", "write", f"{count} {label} edges")
    for message in stats.errors[:_MAX_LOG_ERRORS]:
        _log(lines, "error", "write", message)
    if len(stats.errors) > _MAX_LOG_ERRORS:
        _log(lines, "info", "write", f"… and {len(stats.errors) - _MAX_LOG_ERRORS} more errors")
    _log(
        lines,
        "info",
        "done",
        f"{stats.vertices_created} vertices, {stats.edges_created} edges in {stats.duration_seconds:.2f}s",
    )

    now = datetime.now(UTC)
    job = ImportJob(
        dataset_id=dataset.id,
        kind="bulk",
        # Errors with nothing written is a failed load; errors alongside writes is
        # a partial one, which `--skip-on-error` asked for.
        status="failed" if stats.errors and written == 0 else "succeeded",
        # No thinking: the fast path has no steps, and inventing four would draw a
        # trace of work that never happened (BD8).
        thinking_id=None,
        model_version_id=None,
        records_total=written + failed,
        records_processed=written,
        error_count=len(stats.errors),
        report={"errors": errors, "groups": group_report(errors)} if errors else {},
        logs=lines,
        actor_id=actor_id,
        actor_label=actor_label,
        invocation=invocation,
        started_at=now,
        finished_at=now,
    )
    session.add(job)
    await session.flush()

    dataset.record_counts = {
        "nodes": dict(stats.vertices_by_label),
        "edges": dict(stats.edges_by_label),
    }
    dataset.last_job_id = job.id
    await session.commit()
    return job
