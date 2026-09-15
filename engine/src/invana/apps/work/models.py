"""SQLAlchemy models for ``tasks`` and ``task_dependencies`` (docs/for-developers/modules/work/spec.md)."""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from invana.core.models import Base

# ``tasks.project_id`` FKs this table, and a conftest that imports only
# ``work.models`` would otherwise register the FK against metadata that has no
# ``projects`` in it. Importing the target keeps ``create_all`` self-sufficient.
from invana.apps.projects.models import Project  # noqa: F401  isort: skip

# Sub-tasks are allowed three deep. Past that a task is a project.
MAX_TASK_DEPTH = 3


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class TaskStatus(enum.StrEnum):
    """The states of a task (docs/for-developers/modules/work/spec.md)

    The one that carries the design is ``review``: **an agent never marks its
    own task done.** It posts a result and a human accepts — the governance
    seam, and the capture signal the learning loop reads (docs/for-developers/modules/agents/spec.md).
    """

    open = "open"
    assigned = "assigned"
    in_progress = "in_progress"
    needs_input = "needs_input"
    blocked = "blocked"
    review = "review"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"


TERMINAL_TASK_STATUSES = frozenset({TaskStatus.done, TaskStatus.failed, TaskStatus.cancelled})
OPEN_TASK_STATUSES = frozenset(
    {
        TaskStatus.open,
        TaskStatus.assigned,
        TaskStatus.in_progress,
        TaskStatus.needs_input,
        TaskStatus.blocked,
        TaskStatus.review,
    }
)


class DependencyKind(enum.StrEnum):
    # The only kind in MVP. ``binds`` (below) is where a dependency that also
    # *feeds* its result would go — a chain of thoughts at the task level.
    finish_to_start = "finish_to_start"


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Nullable: a task may live in its graph's "No project" bucket.
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # *Part of* — the parent cannot go `review` while a child is open. Distinct
    # from `task_dependencies`, which is *after* (§ 6.2a keeps them apart).
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True, index=True
    )

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    # The goal as prose. **This is the intent an agent plans from** — a
    # task-triggered thinking starts at *Plan* because the body already is an
    # intent (docs/for-developers/modules/agents/spec.md).
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # What "done" means. Prose in v1; the Verify step reads the result, not this.
    acceptance: Mapped[str] = mapped_column(Text, default="", nullable=False)

    status: Mapped[str] = mapped_column(String(16), default=TaskStatus.open.value, nullable=False, index=True)
    # Polymorphic principal ref: "user" | "agent", or NULL for unassigned.
    assignee_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    assignee_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_by_kind: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    created_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    # The assignee's final statement, pointing at the record rather than
    # restating it: {summary, thinking_ids[], emitted: [{thinking_id, seq, kind}]}.
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Why the task is blocked, in words, so the row explains itself.
    blocked_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    @property
    def is_open(self) -> bool:
        return self.status in {s.value for s in OPEN_TASK_STATUSES}


class TaskDependency(Base):
    """*After* — this task may not start until that one is ``done``."""

    __tablename__ = "task_dependencies"
    __table_args__ = (UniqueConstraint("task_id", "depends_on_id", name="uq_task_dependency"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    depends_on_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(24), default=DependencyKind.finish_to_start.value, nullable=False)
    # Reserved (docs/for-developers/modules/work/spec.mda): a dependency that also *feeds* its result —
    # {"baseline": "${tasks.t2.result.emitted[metric]}"} — is a chain of
    # thoughts one layer up. Not built; the column keeps it additive (R2, R5).
    binds: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by_kind: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    created_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
