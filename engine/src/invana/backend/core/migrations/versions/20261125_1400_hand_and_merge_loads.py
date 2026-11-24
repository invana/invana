"""Loads typed by hand and merges: ``how`` gains fix, add and merge (hand is gone), with what they were given and why.

Revision ID: 8d2f6a4c1e57
Revises: 3b7e1d9f5a28
Created: 2026-11-25 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8d2f6a4c1e57"
down_revision: str | None = "3b7e1d9f5a28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COUNTS = ("merged", "edges_moved", "edges_dropped")


def upgrade() -> None:
    op.execute("ALTER TYPE load_how RENAME VALUE 'hand' TO 'fix'")
    op.execute("ALTER TYPE load_how ADD VALUE 'add' AFTER 'fix'")
    op.execute("ALTER TYPE load_how ADD VALUE 'merge' AFTER 'add'")
    op.add_column("loads", sa.Column("input", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("loads", sa.Column("note", sa.Text(), nullable=True))
    for name in COUNTS:
        op.add_column("loads", sa.Column(name, sa.Integer(), server_default="0", nullable=False))
        op.alter_column("loads", name, server_default=None)


def downgrade() -> None:
    for name in reversed(COUNTS):
        op.drop_column("loads", name)
    op.drop_column("loads", "note")
    op.drop_column("loads", "input")
    # Postgres cannot drop an enum value: the type is made again, and fix, add and merge all become hand.
    op.execute("ALTER TYPE load_how RENAME TO load_how_new")
    op.execute("CREATE TYPE load_how AS ENUM ('upload', 'connection', 'hand', 'undo')")
    op.execute(
        "ALTER TABLE loads ALTER COLUMN how TYPE load_how USING "
        "(CASE WHEN how::text IN ('fix', 'add', 'merge') THEN 'hand' ELSE how::text END)::load_how"
    )
    op.execute("DROP TYPE load_how_new")
