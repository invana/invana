"""A proposal may have no turn: one Invana writes from a refusal (a hidden model's Fix), never an LLM.

Revision ID: 4e8a1c6d2b90
Revises: 7b3d2f9e6a14
Created: 2026-12-28 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4e8a1c6d2b90"
down_revision: str | None = "7b3d2f9e6a14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("assistant_proposals", "turn_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM assistant_proposals WHERE turn_id IS NULL")
    op.alter_column("assistant_proposals", "turn_id", existing_type=sa.Uuid(), nullable=False)
