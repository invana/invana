"""SQLAlchemy models for ``projects`` and ``project_assignments`` (docs/for-developers/modules/work/spec.md)."""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from invana.modeller.models import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class ProjectStatus(enum.StrEnum):
    active = "active"
    # Tasks freeze read-only; running thinkings finish rather than being killed.
    archived = "archived"


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("graph_id", "key", name="uq_project_graph_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # URL-safe handle, unique per graph — projects are addressed by key, not id,
    # because a person types them.
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default=ProjectStatus.active.value, nullable=False)

    created_by_kind: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    created_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class ProjectAssignment(Base):
    """Staffing — *a default, not a permission* (docs/for-developers/modules/work/spec.md).

    A principal staffed on a project appears in its assignee picker. An agent
    that is *not* staffed may still be assigned explicitly; nothing here grants
    or withholds access, which stays Graph membership's job.
    """

    __tablename__ = "project_assignments"
    __table_args__ = (UniqueConstraint("project_id", "principal_kind", "principal_id", name="uq_project_assignment"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # "user" | "agent" — polymorphic, like every other principal ref (D5).
    principal_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    principal_id: Mapped[str] = mapped_column(String(36), nullable=False)
    assigned_by_kind: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    assigned_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
