"""Every person's Model built-in reads datasets and proposes loads: it gains ``datasets.read`` and ``loads.propose``.

A built-in made from now on has them from the start; this gives them to the ones already made.

Revision ID: 2c6a9e4f1b78
Revises: 5d1e7b3a9c42
Created: 2026-12-26 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2c6a9e4f1b78"
down_revision: str | None = "5d1e7b3a9c42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADDED = ["datasets.read", "loads.propose"]


def upgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE agents SET skills = skills || ARRAY(SELECT s FROM unnest(CAST(:added AS text[])) s "
            "WHERE NOT s = ANY(skills)) WHERE builtin_key = 'model'"
        ),
        {"added": ADDED},
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE agents SET skills = ARRAY(SELECT s FROM unnest(skills) s "
            "WHERE NOT s = ANY(CAST(:added AS text[]))) WHERE builtin_key = 'model'"
        ),
        {"added": ADDED},
    )
