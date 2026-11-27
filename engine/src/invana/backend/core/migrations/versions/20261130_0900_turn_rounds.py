"""``assistant_turns.rounds``: when the LLM was thinking in a turn, round by round, beside the tool calls it asked for.

Revision ID: 3b7e9d1c5a24
Revises: 6d4b2f8a1e93
Created: 2026-11-30 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3b7e9d1c5a24"
down_revision: str | None = "6d4b2f8a1e93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "assistant_turns",
        sa.Column("rounds", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("assistant_turns", "rounds")
