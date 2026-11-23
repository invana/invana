"""The dataset a dataset tool read, on every tool call and in the daily roll-up (SQL, Block 3b).

Revision ID: 8d2f4a1c6e73
Revises: 5b1d7e0c9a42
Created: 2026-11-24 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8d2f4a1c6e73"
down_revision: str | None = "5b1d7e0c9a42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KEY = ["day", "connection_id", "tool", "user_id", "world_id"]


def upgrade() -> None:
    op.add_column("access_events", sa.Column("dataset", sa.Text(), nullable=True))
    op.add_column("usage_daily", sa.Column("dataset", sa.Text(), nullable=True))
    op.drop_constraint("uq_usage_daily_key", "usage_daily", type_="unique")
    op.create_unique_constraint(
        "uq_usage_daily_key", "usage_daily", [*KEY[:3], "dataset", *KEY[3:]], postgresql_nulls_not_distinct=True
    )


def downgrade() -> None:
    op.drop_constraint("uq_usage_daily_key", "usage_daily", type_="unique")
    op.execute("DELETE FROM usage_daily WHERE dataset IS NOT NULL")
    op.create_unique_constraint("uq_usage_daily_key", "usage_daily", KEY, postgresql_nulls_not_distinct=True)
    op.drop_column("usage_daily", "dataset")
    op.drop_column("access_events", "dataset")
