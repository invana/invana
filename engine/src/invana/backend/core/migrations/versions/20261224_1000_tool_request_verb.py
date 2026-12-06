"""A tool request keeps its tool's verb and destructive mark, as the person was asked.

A request saved before reads ``read`` and not destructive.

Revision ID: 8f4c2a9d1e57
Revises: 3b8e5d2f7a61
Created: 2026-12-24 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8f4c2a9d1e57"
down_revision: str | None = "3b8e5d2f7a61"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tool_requests", sa.Column("verb", sa.Text(), nullable=False, server_default="read"))
    op.add_column("tool_requests", sa.Column("destructive", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column("tool_requests", "verb", server_default=None)
    op.alter_column("tool_requests", "destructive", server_default=None)


def downgrade() -> None:
    op.drop_column("tool_requests", "destructive")
    op.drop_column("tool_requests", "verb")
