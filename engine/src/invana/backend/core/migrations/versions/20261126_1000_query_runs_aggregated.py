"""``query_runs.aggregated``: the properties an aggregate grouped or measured, by type key.

Revision ID: 7b3d9e5a1c84
Revises: 4c7e1a9b3f62
Created: 2026-11-26 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7b3d9e5a1c84"
down_revision: str | None = "4c7e1a9b3f62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "query_runs",
        sa.Column("aggregated", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("query_runs", "aggregated")
