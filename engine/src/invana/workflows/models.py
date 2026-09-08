"""SQLAlchemy model for ``workflows`` — the library entries (docs/for-developers/modules/agents/spec.md)."""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from invana.modeller.models import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class WorkflowSource(enum.StrEnum):
    # Shipped with Invana; re-seeded from the registry at startup.
    seeded = "seeded"
    # A plan that served, reviewed and promoted by a human (the one write).
    promoted = "promoted"
    # A generated plan that served but has not been promoted. Visible in the
    # library so a human can find it and decide; never selected automatically.
    candidate = "candidate"


class Workflow(Base):
    __tablename__ = "workflows"
    __table_args__ = (UniqueConstraint("graph_id", "key", "version", name="uq_workflow_graph_key_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    # Versions are immutable: promoting a changed shape mints `key@n+1` rather
    # than editing `key@n`, so a promoted plan is diffable against the one it
    # came from (docs/for-developers/modules/agents/spec.md V3).
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # {"steps": [...]} in the envelope grammar.
    spec: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Which `intent.kind` values this entry serves — the Plan step's map.
    intents: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    source: Mapped[str] = mapped_column(String(16), default=WorkflowSource.seeded.value, nullable=False)
    promoted_from_thinking_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by_kind: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    created_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    @property
    def ref(self) -> str:
        return f"{self.key}@{self.version}"
