"""The limit a turn ended at.

``assistant_turns.limit`` (``steps`` · ``tokens``, null when the LLM answered on its own) and ``limit_at``, the
limit's value in effect then.

Revision ID: 3d8f1b6a2c47
Revises: 7a4c2e8f9b15
Created: 2026-12-14 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3d8f1b6a2c47"
down_revision: str | None = "7a4c2e8f9b15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TURN_LIMIT = postgresql.ENUM("steps", "tokens", name="assistant_turn_limit")


def upgrade() -> None:
    TURN_LIMIT.create(op.get_bind(), checkfirst=True)
    op.add_column("assistant_turns", sa.Column("limit", TURN_LIMIT, nullable=True))
    op.add_column("assistant_turns", sa.Column("limit_at", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("assistant_turns", "limit_at")
    op.drop_column("assistant_turns", "limit")
    TURN_LIMIT.drop(op.get_bind(), checkfirst=True)
