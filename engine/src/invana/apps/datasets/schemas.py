"""Pydantic response schemas for the dataset read API
(docs/for-developers/modules/bring-data-in/features/load-data.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

# ``model_id`` / ``model_version_id`` collide with Pydantic's protected ``model_``
# namespace — opt out so they're plain fields.
_CONFIG = {"from_attributes": True, "protected_namespaces": ()}


class ImportJobSummary(BaseModel):
    id: str
    dataset_id: str | None = None
    # ``import`` (validated) or ``bulk`` (``invana loader``, no report, no provenance).
    kind: str = "import"
    status: str
    model_version_id: str | None
    # The run this run ran as — its trace is the step card an answer uses
    # (docs/for-developers/modules/bring-data-in/spec.md BD7, BD8).
    run_id: str | None = None
    records_total: int
    records_processed: int
    error_count: int
    warning_count: int
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    # Who ran it and how (BD10).
    actor_id: str | None = None
    actor_label: str | None = None
    invocation: str | None = None

    model_config = _CONFIG


class ImportJobResponse(ImportJobSummary):
    report: dict[str, Any]
    logs: list[dict[str, Any]]


class ImportRunSummary(ImportJobSummary):
    """A row of the journal (IW7).

    The dataset is a facet of the run here, not the other way round: a row has to
    read on its own — *which dataset, against which model version* — because the
    journal is one list across every dataset in the Graph.
    """

    dataset_name: str | None = None
    model_name: str | None = None
    model_version: str | None = None


class ImportRunResponse(ImportRunSummary):
    """One run in full — its report and the lines it wrote (IW9)."""

    report: dict[str, Any] = {}
    logs: list[dict[str, Any]] = []


class ImportRunPage(BaseModel):
    """A page of the journal, newest first.

    ``next_cursor`` is a keyset, not an offset: runs arrive while a person reads,
    and an offset would show them a row twice or not at all.
    """

    runs: list[ImportRunSummary] = []
    next_cursor: str | None = None


class RejectionGroup(BaseModel):
    """Rejections grouped by reason (IW2) — the count is the headline."""

    reason: str
    count: int
    files: dict[str, int] = {}
    samples: list[dict[str, Any]] = []


class ValidationReport(BaseModel):
    """What a run rejected, and what it was checked against."""

    job_id: str
    status: str
    model_version_id: str | None = None
    records_total: int = 0
    records_processed: int = 0
    reported: int = 0
    groups: list[RejectionGroup] = []
    fatal: str | None = None

    model_config = _CONFIG


class WrittenElement(BaseModel):
    """One node or edge a dataset record created (IW1)."""

    kind: str
    id: str | None = None
    labels: list[str] = []
    properties: dict[str, Any] = {}


class RecordProvenance(BaseModel):
    """From a record, everything it wrote — the other direction of IW1.

    ``run_id`` names the TaskRun that wrote the element, read off the element's
    own `_inv_run_id` stamp. It was `job_id` while an import's record of itself
    was an `import_jobs` row (task-model-migration § 6.6).
    """

    dataset_id: str
    record_id: str
    run_id: str | None = None
    elements: list[WrittenElement] = []


class DatasetSummary(BaseModel):
    id: str
    graph_id: str
    model_id: str | None
    name: str
    description: str
    record_counts: dict[str, Any]
    # What the counts were checked against. A count with no version behind it is
    # a number nobody can check (IW5).
    model_name: str | None = None
    model_version: str | None = None
    storage_uri: str = ""
    last_job_id: str | None
    latest_status: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = _CONFIG


class DatasetResponse(DatasetSummary):
    jobs: list[ImportJobSummary] = []
