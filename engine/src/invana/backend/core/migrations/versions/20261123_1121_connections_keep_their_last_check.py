"""Connections keep their last check (Connectors, Block 3a).

Revision ID: 2e9581e6f0c2
Revises: 772ed4da733a
Created: 2026-11-23 11:21:55.681365
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2e9581e6f0c2"
down_revision: str | None = "772ed4da733a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("connections", sa.Column("last_check_ok", sa.Boolean(), nullable=True))
    op.add_column("connections", sa.Column("last_check_version", sa.Text(), nullable=True))
    op.add_column("connections", sa.Column("last_check_latency_ms", sa.Double(), nullable=True))
    op.add_column("connections", sa.Column("last_check_error", sa.Text(), nullable=True))
    op.add_column("connections", sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("connections", "last_checked_at")
    op.drop_column("connections", "last_check_error")
    op.drop_column("connections", "last_check_latency_ms")
    op.drop_column("connections", "last_check_version")
    op.drop_column("connections", "last_check_ok")
