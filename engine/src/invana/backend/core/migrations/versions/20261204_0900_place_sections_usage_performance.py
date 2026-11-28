"""A place can be the Usage or the Performance page of Health.

Adds ``usage`` and ``performance`` to the ``place_section`` type, so a person's place on those pages is kept like any
other. Postgres cannot drop an enum value, so the downgrade moves those places to ``global_model`` and rebuilds the
type without them.

Revision ID: 3a7e5c1d9b20
Revises: 8c3d1f6a2b47
Created: 2026-12-04 09:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "3a7e5c1d9b20"
down_revision: str | None = "8c3d1f6a2b47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADDED = ("usage", "performance")


def upgrade() -> None:
    for value in ADDED:
        op.execute(f"ALTER TYPE place_section ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    op.execute("UPDATE user_places SET section = 'global_model' WHERE section::text IN ('usage', 'performance')")
    op.execute("ALTER TYPE place_section RENAME TO place_section_old")
    op.execute(
        "CREATE TYPE place_section AS ENUM ('explore', 'board', 'global_model', 'database', 'guardrails', 'model', "
        "'type', 'records', 'type_records', 'record', 'loads', 'load', 'world')"
    )
    op.execute("ALTER TABLE user_places ALTER COLUMN section TYPE place_section USING section::text::place_section")
    op.execute("DROP TYPE place_section_old")
