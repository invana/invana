"""Paths for datasets and import runs.

Defines no function — path to view, nothing else.
"""

from __future__ import annotations

from fastapi import APIRouter

from invana.apps.datasets.schemas import (
    DatasetResponse,
    DatasetSummary,
    ImportJobResponse,
    ImportJobSummary,
    ImportRunPage,
    ImportRunResponse,
    RecordProvenance,
    ValidationReport,
)
from invana.server.datasets import views

datasets_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/datasets", tags=["datasets"])
imports_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/imports", tags=["imports"])

datasets_router.get("", response_model=list[DatasetSummary])(views.list_datasets)
datasets_router.get("/{dataset_id}", response_model=DatasetResponse)(views.get_dataset)
datasets_router.get("/{dataset_id}/jobs", response_model=list[ImportJobSummary])(views.list_jobs)
datasets_router.get("/{dataset_id}/jobs/{job_id}", response_model=ImportJobResponse)(views.get_job)
datasets_router.get("/{dataset_id}/jobs/{job_id}/report", response_model=ValidationReport)(views.get_report)
datasets_router.get("/{dataset_id}/records/{record_id}", response_model=RecordProvenance)(views.get_record_provenance)
imports_router.get("", response_model=ImportRunPage)(views.list_runs)
imports_router.get("/{run_id}", response_model=ImportRunResponse)(views.get_run)
imports_router.get("/{run_id}/report", response_model=ValidationReport)(views.get_run_report)
