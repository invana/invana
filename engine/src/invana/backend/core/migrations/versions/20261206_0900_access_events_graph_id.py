"""A governance event names its Graph: ``access_events.graph_id``, with no foreign key so the event outlives the
Graph, indexed with ``id`` so a Graph's History pages newest first.

Revision ID: 3e8b1f6a9c27
Revises: 7a4c9e2d6b18
Created: 2026-12-06 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3e8b1f6a9c27"
down_revision: str | None = "7a4c9e2d6b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("access_events", sa.Column("graph_id", sa.Uuid(), nullable=True))
    op.create_index("ix_access_events_graph_id_id", "access_events", ["graph_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_access_events_graph_id_id", table_name="access_events")
    op.drop_column("access_events", "graph_id")
