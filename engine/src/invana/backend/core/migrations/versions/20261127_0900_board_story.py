"""``boards.story``: a board's story, told by the assistant; null until told.

Revision ID: 5e2a8c4d7b19
Revises: 7b3d9e5a1c84
Created: 2026-11-27 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5e2a8c4d7b19"
down_revision: str | None = "7b3d9e5a1c84"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("boards", sa.Column("story", postgresql.JSONB(), nullable=True))
    op.add_column("boards", sa.Column("story_version", sa.Integer(), server_default="1", nullable=False))


def downgrade() -> None:
    op.drop_column("boards", "story_version")
    op.drop_column("boards", "story")
