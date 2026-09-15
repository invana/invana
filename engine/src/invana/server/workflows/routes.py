"""Paths for the workflow library, under
``/api/v1/u/{username}/{graphSlug}/workflows``.

Defines no function — path to view, nothing else.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from invana.apps.workflows.schemas import (
    RunRow,
    WorkflowDetail,
    WorkflowListResponse,
    WorkflowRead,
)
from invana.server.workflows import views

workflows_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/workflows", tags=["workflows"])

workflows_router.get("", response_model=WorkflowListResponse)(views.list_workflows)
workflows_router.get("/{key}", response_model=WorkflowDetail)(views.get_workflow)
workflows_router.get("/{key}/runs", response_model=list[RunRow])(views.workflow_runs)
workflows_router.get("/{key}/export")(views.export_workflow)
workflows_router.post("/promote", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED)(views.promote)
