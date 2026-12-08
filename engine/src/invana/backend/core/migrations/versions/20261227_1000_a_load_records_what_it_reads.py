"""A load from a connection records the exact name it reads (``read_as``): the source's version of the dataset, so a
newer one never changes what it reads, and a source that keeps versions knows which to keep.

Revision ID: 7b3d2f9e6a14
Revises: 2c6a9e4f1b78
Created: 2026-12-27 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b3d2f9e6a14"
down_revision: str | None = "2c6a9e4f1b78"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("loads", sa.Column("read_as", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("loads", "read_as")
