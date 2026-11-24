"""A load keeps its source's columns, so a mapping is checked without reading the source again.

Revision ID: 9c4f2a6e8b13
Revises: 5e8b3d1a7c26
Created: 2026-11-25 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9c4f2a6e8b13"
down_revision: str | None = "5e8b3d1a7c26"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "loads",
        sa.Column("columns", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("loads", "columns")
