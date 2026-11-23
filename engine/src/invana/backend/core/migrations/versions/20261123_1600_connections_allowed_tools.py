"""The tools a connection may call (Tools, Block 3c).

Revision ID: 7c3e9a1f4b20
Revises: 0ce89c2d3457
Created: 2026-11-23 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7c3e9a1f4b20"
down_revision: str | None = "0ce89c2d3457"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("connections", sa.Column("allowed_tools", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("connections", "allowed_tools")
