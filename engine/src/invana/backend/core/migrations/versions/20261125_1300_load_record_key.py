"""A load's record keeps its key as written, so an undo deletes and restores it by its own type.

Revision ID: 3b7e1d9f5a28
Revises: 9c4f2a6e8b13
Created: 2026-11-25 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3b7e1d9f5a28"
down_revision: str | None = "9c4f2a6e8b13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("load_records", sa.Column("key", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("load_records", "key")
