"""Baseline: an empty schema, so ``alembic_version`` exists.

Revision ID: 0b7e3c1a9f42
Revises:
Created: 2026-11-22 12:00:00
"""

from collections.abc import Sequence

revision: str = "0b7e3c1a9f42"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
