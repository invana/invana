"""An undo is its own step kind.

``run_step_kind`` gains ``file_undo``: the person putting back what an agent's write replaced, which Activity never
counts as a write.

Revision ID: 4f7b2d9e6a31
Revises: 9c2e5a7d4b18
Created: 2026-12-16 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "4f7b2d9e6a31"
down_revision: str | None = "9c2e5a7d4b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE run_step_kind ADD VALUE IF NOT EXISTS 'file_undo'")


def downgrade() -> None:
    """Postgres cannot drop an enum value; an unused one is harmless."""
