"""Dataset read endpoints — graph-scoped under /u/{username}/{graphSlug}/datasets.

**This surface never writes** (docs/for-developers/modules/bring-data-in/features/inspect-what-landed.md
IW3). Imports are triggered by the CLI — a load is a scripted, repeatable act, not
a click (BD6) — and everything here reads what one left behind: the runs, the
report grouped by reason, and provenance in both directions.

Routes
------
GET /                                    the Graph's datasets, with what they were validated against
GET /{dataset_id}                        one dataset and its runs
GET /{dataset_id}/jobs                   its runs, oldest first
GET /{dataset_id}/jobs/{job_id}          one run in full
GET /{dataset_id}/jobs/{job_id}/report   the run's rejections, grouped by reason
GET /{dataset_id}/records/{record_id}    what one record wrote into the graph

The journal (IW7) is the other router here, under /u/{username}/{graphSlug}/imports:

GET /                                    every run in the Graph, newest first
GET /{run_id}                            one run in full — its report and its log
GET /{run_id}/report                     the same run's rejections, grouped
"""

from __future__ import annotations

from datetime import datetime
from http import HTTPStatus

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from invana.apps.datasets.models import Dataset, ImportJob
from invana.apps.datasets.schemas import (
    DatasetResponse,
    DatasetSummary,
    ImportJobResponse,
    ImportJobSummary,
    ImportRunPage,
    ImportRunResponse,
    ImportRunSummary,
    RecordProvenance,
    RejectionGroup,
    ValidationReport,
    WrittenElement,
)
from invana.apps.graphs.deps import require_graph_member, resolve_graph_by_username_slug
from invana.apps.graphs.manager import GraphConnectionManager
from invana.apps.graphs.models import Graph, GraphMember
from invana.apps.graphs.query_service import QueryExecutionError, execute_query
from invana.apps.modeller.store import ModelStore
from invana.core.auth.deps import get_current_user
from invana.core.auth.models import User
from invana.core.db import get_session

datasets_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/datasets", tags=["datasets"])
imports_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/imports", tags=["imports"])

_store = ModelStore()


def _get_manager(request: Request) -> GraphConnectionManager:
    return request.app.state.graph_connection_manager


def _report_of(job: ImportJob) -> ValidationReport:
    """One run's rejections, grouped by reason (IW2)."""
    report = job.report or {}
    return ValidationReport(
        job_id=job.id,
        status=job.status,
        model_version_id=job.model_version_id,
        records_total=job.records_total,
        records_processed=job.records_processed,
        reported=job.error_count,
        groups=[RejectionGroup(**group) for group in (report.get("groups") or [])],
        fatal=report.get("fatal"),
    )


def _latest_status(dataset: Dataset) -> str | None:
    # Dataset.jobs is ordered by created_at ascending → last is most recent.
    return dataset.jobs[-1].status if dataset.jobs else None


async def _summary(session: AsyncSession, dataset: Dataset) -> DatasetSummary:
    """A dataset row, with the model **and version** its counts were checked against (IW5)."""
    summary = DatasetSummary.model_validate(dataset)
    summary.latest_status = _latest_status(dataset)
    if dataset.model_id:
        model = await _store.get_graph_model(session, dataset.model_id)
        summary.model_name = model.name if model else None
    last = dataset.jobs[-1] if dataset.jobs else None
    if last and last.model_version_id:
        version = await _store.get_version(session, last.model_version_id)
        summary.model_version = version.version if version else None
    return summary


async def _get_dataset_or_404(session: AsyncSession, graph_id: str, dataset_id: str) -> Dataset:
    stmt = select(Dataset).where(Dataset.id == dataset_id).options(selectinload(Dataset.jobs))
    dataset = (await session.execute(stmt)).scalar_one_or_none()
    if dataset is None or dataset.graph_id != graph_id:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail={"error": "dataset_not_found", "dataset_id": dataset_id})
    return dataset


@datasets_router.get("", response_model=list[DatasetSummary])
async def list_datasets(
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> list[DatasetSummary]:
    stmt = (
        select(Dataset)
        .where(Dataset.graph_id == graph.id)
        .options(selectinload(Dataset.jobs))
        .order_by(Dataset.created_at)
    )
    datasets = (await session.execute(stmt)).scalars().all()
    return [await _summary(session, d) for d in datasets]


@datasets_router.get("/{dataset_id}", response_model=DatasetResponse)
async def get_dataset(
    dataset_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> DatasetResponse:
    dataset = await _get_dataset_or_404(session, graph.id, dataset_id)
    summary = await _summary(session, dataset)
    resp = DatasetResponse.model_validate(dataset)
    resp.latest_status = summary.latest_status
    resp.model_name = summary.model_name
    resp.model_version = summary.model_version
    return resp


@datasets_router.get("/{dataset_id}/jobs", response_model=list[ImportJobSummary])
async def list_jobs(
    dataset_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> list[ImportJobSummary]:
    await _get_dataset_or_404(session, graph.id, dataset_id)
    stmt = select(ImportJob).where(ImportJob.dataset_id == dataset_id).order_by(ImportJob.created_at.desc())
    jobs = (await session.execute(stmt)).scalars().all()
    return [ImportJobSummary.model_validate(j) for j in jobs]


@datasets_router.get("/{dataset_id}/jobs/{job_id}", response_model=ImportJobResponse)
async def get_job(
    dataset_id: str = Path(...),
    job_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> ImportJobResponse:
    await _get_dataset_or_404(session, graph.id, dataset_id)
    job = (
        await session.execute(select(ImportJob).where(ImportJob.id == job_id, ImportJob.dataset_id == dataset_id))
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail={"error": "job_not_found", "job_id": job_id})
    return ImportJobResponse.model_validate(job)


@datasets_router.get("/{dataset_id}/jobs/{job_id}/report", response_model=ValidationReport)
async def get_report(
    dataset_id: str = Path(...),
    job_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> ValidationReport:
    """What a run rejected, grouped by reason (IW2).

    One bad column reads as one line with a count; the sample rows underneath are
    the detail, not the headline.
    """
    await _get_dataset_or_404(session, graph.id, dataset_id)
    job = (await session.execute(select(ImportJob).where(ImportJob.id == job_id))).scalar_one_or_none()
    if job is None or job.dataset_id != dataset_id:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail={"error": "job_not_found", "job_id": job_id})
    return _report_of(job)


@datasets_router.get("/{dataset_id}/records/{record_id}", response_model=RecordProvenance)
async def get_record_provenance(
    dataset_id: str = Path(...),
    record_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    manager: GraphConnectionManager = Depends(_get_manager),
    session: AsyncSession = Depends(get_session),
) -> RecordProvenance:
    """Everything one dataset record wrote into the graph (IW1).

    The other direction needs no route: a node carries `_inv_dataset_id`,
    `_inv_record_id`, `_inv_file` and `_inv_job_id` on itself, so the inspector
    reads them off the node it already has.
    """
    dataset = await _get_dataset_or_404(session, graph.id, dataset_id)
    query = (
        "MATCH (n) WHERE n._inv_dataset_id = $dataset_id AND n._inv_record_id = $record_id "
        "RETURN labels(n) AS labels, properties(n) AS properties, n._inv_job_id AS job_id"
    )
    try:
        result = await execute_query(
            session,
            graph=graph,
            manager=manager,
            query=query,
            parameters={"dataset_id": dataset.id, "record_id": record_id},
            actor_id=user.id,
        )
    except QueryExecutionError as exc:
        raise HTTPException(
            HTTPStatus.BAD_GATEWAY,
            detail={"error": "provenance_lookup_failed", "message": str(exc)},
        ) from exc
    await session.commit()

    rows = result.rows or []
    elements = [
        WrittenElement(
            kind="node",
            id=str((row.get("properties") or {}).get("id") or ""),
            labels=list(row.get("labels") or []),
            properties=row.get("properties") or {},
        )
        for row in rows
    ]
    return RecordProvenance(
        dataset_id=dataset.id,
        record_id=record_id,
        job_id=next((row.get("job_id") for row in rows if row.get("job_id")), None),
        elements=elements,
    )


# ─────────────────────────────────────────────────────────────────────────────
# The journal (IW7)
#
# One list of runs across every dataset in the Graph, newest first. The dataset
# stops being the way in: what a person wants after a load is *what happened*,
# and that question is answered in time order. A dataset is reached from the run
# that wrote it.
# ─────────────────────────────────────────────────────────────────────────────

_PAGE_DEFAULT = 50
_PAGE_MAX = 200


def _encode_cursor(job: ImportJob) -> str:
    return f"{job.created_at.isoformat()}|{job.id}"


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    raw_ts, _, job_id = cursor.partition("|")
    try:
        return datetime.fromisoformat(raw_ts), job_id
    except ValueError as exc:
        raise HTTPException(HTTPStatus.BAD_REQUEST, detail={"error": "bad_cursor", "cursor": cursor}) from exc


async def _run_summaries(session: AsyncSession, rows: list[tuple[ImportJob, Dataset]]) -> list[ImportRunSummary]:
    """Journal rows — each naming its dataset and the model version it checked against.

    A row has to read on its own, so the names are resolved here rather than left
    as ids for the client to chase. The two caches are what keep that from being
    a lookup per run.
    """
    model_names: dict[str, str | None] = {}
    version_names: dict[str, str | None] = {}
    summaries: list[ImportRunSummary] = []
    for job, dataset in rows:
        summary = ImportRunSummary.model_validate(job)
        summary.dataset_id = dataset.id
        summary.dataset_name = dataset.name
        if dataset.model_id:
            if dataset.model_id not in model_names:
                model = await _store.get_graph_model(session, dataset.model_id)
                model_names[dataset.model_id] = model.name if model else None
            summary.model_name = model_names[dataset.model_id]
        if job.model_version_id:
            if job.model_version_id not in version_names:
                version = await _store.get_version(session, job.model_version_id)
                version_names[job.model_version_id] = version.version if version else None
            summary.model_version = version_names[job.model_version_id]
        summaries.append(summary)
    return summaries


async def _get_run_or_404(session: AsyncSession, graph_id: str, run_id: str) -> tuple[ImportJob, Dataset]:
    stmt = (
        select(ImportJob, Dataset)
        .join(Dataset, Dataset.id == ImportJob.dataset_id)
        .where(ImportJob.id == run_id, Dataset.graph_id == graph_id)
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail={"error": "run_not_found", "run_id": run_id})
    return row[0], row[1]


@imports_router.get("", response_model=ImportRunPage)
async def list_runs(
    status: str | None = Query(None, description="queued · running · succeeded · failed · cancelled"),
    dataset_id: str | None = Query(None, description="Narrow to one dataset."),
    since: datetime | None = Query(None, description="Only runs created at or after this instant."),
    limit: int = Query(_PAGE_DEFAULT, ge=1, le=_PAGE_MAX),
    cursor: str | None = Query(None, description="From a previous page's next_cursor."),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> ImportRunPage:
    """Every import run in the Graph, newest first.

    Paged by keyset rather than offset: runs arrive while a person is reading,
    and an offset would show them a row twice or skip one entirely.
    """
    stmt = (
        select(ImportJob, Dataset)
        .join(Dataset, Dataset.id == ImportJob.dataset_id)
        .where(Dataset.graph_id == graph.id)
        .order_by(ImportJob.created_at.desc(), ImportJob.id.desc())
        .limit(limit + 1)
    )
    if status:
        stmt = stmt.where(ImportJob.status == status)
    if dataset_id:
        stmt = stmt.where(ImportJob.dataset_id == dataset_id)
    if since:
        stmt = stmt.where(ImportJob.created_at >= since)
    if cursor:
        ts, last_id = _decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                ImportJob.created_at < ts,
                and_(ImportJob.created_at == ts, ImportJob.id < last_id),
            )
        )

    rows = [(row[0], row[1]) for row in (await session.execute(stmt)).all()]
    next_cursor = _encode_cursor(rows[limit - 1][0]) if len(rows) > limit else None
    return ImportRunPage(runs=await _run_summaries(session, rows[:limit]), next_cursor=next_cursor)


@imports_router.get("/{run_id}", response_model=ImportRunResponse)
async def get_run(
    run_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> ImportRunResponse:
    """One run in full — its counts, who ran it, its report and its log (IW9).

    The steps say what the run did; the log says what it saw. An audit journal
    needs both, so both come back on the same read.
    """
    job, dataset = await _get_run_or_404(session, graph.id, run_id)
    summary = (await _run_summaries(session, [(job, dataset)]))[0]
    return ImportRunResponse(**summary.model_dump(), report=job.report or {}, logs=job.logs or [])


@imports_router.get("/{run_id}/report", response_model=ValidationReport)
async def get_run_report(
    run_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> ValidationReport:
    """What the run rejected, grouped by reason (IW2)."""
    job, _dataset = await _get_run_or_404(session, graph.id, run_id)
    return _report_of(job)
