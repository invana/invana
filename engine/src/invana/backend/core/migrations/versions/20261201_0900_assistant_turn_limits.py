"""``assistant_preferences`` gains ``max_tokens`` and ``max_steps``.

Revision ID: 4c8d2e6f1a93
Revises: 9e4a1c7d3b58
Created: 2026-12-01 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4c8d2e6f1a93"
down_revision: str | None = "9e4a1c7d3b58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assistant_preferences", sa.Column("max_tokens", sa.Integer(), nullable=True))
    op.add_column("assistant_preferences", sa.Column("max_steps", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("assistant_preferences", "max_steps")
    op.drop_column("assistant_preferences", "max_tokens")
