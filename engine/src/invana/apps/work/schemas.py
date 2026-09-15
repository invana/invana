"""Pydantic request/response models for the Tasks API (docs/for-developers/modules/work/spec.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    # The goal as prose — this is the intent an agent plans from.
    body: str = Field(default="")
    acceptance: str = Field(default="")
    project_key: str | None = None
    parent_id: str | None = None
    assignee_kind: str | None = Field(default=None, pattern=r"^(user|agent)$")
    assignee_id: str | None = None
    due_at: datetime | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    body: str | None = None
    acceptance: str | None = None
    project_key: str | None = None
    assignee_kind: str | None = Field(default=None, pattern=r"^(user|agent|none)$")
    assignee_id: str | None = None
    due_at: datetime | None = None


class TaskResultRequest(BaseModel):
    summary: str = Field(default="")
    thinking_ids: list[str] = Field(default_factory=list)
    emitted: list[dict[str, Any]] = Field(default_factory=list)


class TaskRejectRequest(BaseModel):
    # Becomes a **new Thought** on the same task — append-only, so the timeline
    # shows every round rather than overwriting the last one.
    note: str = Field(default="")


class TaskAnswerRequest(BaseModel):
    answer: str = Field(..., min_length=1)


class DependencyCreate(BaseModel):
    depends_on_id: str


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    graph_id: str
    project_id: str | None
    parent_id: str | None
    title: str
    body: str
    acceptance: str
    status: str
    assignee_kind: str | None
    assignee_id: str | None
    created_by_kind: str
    created_by_id: str | None
    result: dict[str, Any] | None
    blocked_reason: str | None
    due_at: datetime | None
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    # Resolved for display, so a row needs no second call.
    project_key: str | None = None
    assignee_name: str | None = None
    depends_on: list[str] = []
    blocks: list[str] = []
    sub_task_ids: list[str] = []
    thinking_ids: list[str] = []


class TaskListResponse(BaseModel):
    items: list[TaskRead]
    total: int


class ActivityNode(BaseModel):
    """One row of the § 9.3 tree.

    Two sources, one shape: an ``events`` row (a domain write by anyone) or a
    ``thinking_steps`` row (one attempt, with its skills). ``children`` is built
    from ``parent_event_id`` and ``parent_thinking_id``, never from timestamps.
    """

    id: str
    kind: str  # event · step
    action: str
    label: str
    detail: str = ""
    actor_kind: str | None = None
    actor_id: str | None = None
    actor_name: str | None = None
    on_behalf_of_name: str | None = None
    thinking_id: str | None = None
    status: str | None = None
    skills_offered: list[str] = []
    skills_applied: list[str] = []
    tokens_in: int | None = None
    tokens_out: int | None = None
    at: datetime | None = None
    children: list[ActivityNode] = []


ActivityNode.model_rebuild()


class TaskActivityResponse(BaseModel):
    task_id: str
    nodes: list[ActivityNode]
