"""Pydantic request/response models for the Projects API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    # Derived from the name when omitted — a person should not have to invent a
    # slug to write down a piece of work.
    key: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    description: str = Field(default="")


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    status: str | None = Field(default=None, pattern=r"^(active|archived)$")


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    graph_id: str
    key: str
    name: str
    description: str
    status: str
    created_by_kind: str
    created_by_id: str | None
    created_at: datetime
    updated_at: datetime
    # Counts for the list row's meta line, so the panel needs one call.
    task_count: int = 0
    open_task_count: int = 0


class ProjectListResponse(BaseModel):
    items: list[ProjectRead]
    total: int


class AssignmentCreate(BaseModel):
    principal_kind: str = Field(..., pattern=r"^(user|agent)$")
    principal_id: str


class AssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    principal_kind: str
    principal_id: str
    # Resolved for display; null when the principal is gone.
    principal_name: str | None = None
    assigned_at: datetime


class AssignmentListResponse(BaseModel):
    items: list[AssignmentRead]
    total: int


class PlanTaskRead(BaseModel):
    """One task's derived position — the Plan tab's row and the canvas's card."""

    id: str
    title: str
    status: str
    assignee_kind: str | None
    assignee_id: str | None
    assignee_name: str | None
    due_at: datetime | None
    wave: int
    order: int
    blocked_by: list[str]
    critical: bool
    # A cross-project dependency is allowed within a graph and drawn greyed
    # with the other project's key (docs/for-developers/modules/work/spec.mda).
    project_key: str | None = None


class PlanEdge(BaseModel):
    source: str
    target: str


class ProjectPlanResponse(BaseModel):
    project_key: str | None
    tasks: list[PlanTaskRead]
    edges: list[PlanEdge]
    critical_path: list[str]
