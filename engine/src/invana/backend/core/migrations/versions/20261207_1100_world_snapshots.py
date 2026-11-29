"""What a run read: ``query_runs.version_ids``, the model versions it read, and ``world_snapshots``, its World's
scope kept once per hash while a run names it; ``query_runs.world_hash`` is indexed for the prune. Runs recorded
before this name no versions and have no snapshot.

Revision ID: 19c898fb77a3
Revises: 4f1aa7cc99b1
Created: 2026-12-07 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "19c898fb77a3"
down_revision: str | None = "4f1aa7cc99b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "world_snapshots",
        sa.Column("world_hash", sa.Text(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("scope", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_world_snapshots_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("world_hash", name=op.f("pk_world_snapshots")),
    )
    op.create_index(op.f("ix_world_snapshots_graph_id"), "world_snapshots", ["graph_id"], unique=False)
    op.add_column(
        "query_runs", sa.Column("version_ids", postgresql.ARRAY(sa.Uuid()), server_default="{}", nullable=False)
    )
    op.create_index(op.f("ix_query_runs_world_hash"), "query_runs", ["world_hash"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_query_runs_world_hash"), table_name="query_runs")
    op.drop_column("query_runs", "version_ids")
    op.drop_index(op.f("ix_world_snapshots_graph_id"), table_name="world_snapshots")
    op.drop_table("world_snapshots")
