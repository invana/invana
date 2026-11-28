"""A run stores what it touched, so a model's Usage and Performance can be counted.

Adds ``query_runs.model_ids``, ``type_keys``, ``stitch_ids`` (uuid[]) and ``filtered`` (text[]), each empty by
default, and a GIN index on ``model_ids``. Runs recorded before stay empty and count in no model.

Revision ID: 8c3d1f6a2b47
Revises: 5b7e2c9a4d18
Created: 2026-12-03 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8c3d1f6a2b47"
down_revision: str | None = "5b7e2c9a4d18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUIDS = ("model_ids", "type_keys", "stitch_ids")


def upgrade() -> None:
    for name in UUIDS:
        op.add_column(
            "query_runs",
            sa.Column(name, postgresql.ARRAY(sa.Uuid()), server_default="{}", nullable=False),
        )
    op.add_column("query_runs", sa.Column("filtered", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False))
    op.create_index("ix_query_runs_model_ids", "query_runs", ["model_ids"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_query_runs_model_ids", table_name="query_runs", postgresql_using="gin")
    for name in ("filtered", *UUIDS):
        op.drop_column("query_runs", name)
