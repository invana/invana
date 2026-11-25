"""``ontology_node_types.geo``: where a type's nodes are; a World's box reads it, so its ``lat`` and ``lon`` fields go.

Revision ID: 8c1f4a7e2d36
Revises: 5e2a8c4d7b19
Created: 2026-11-28 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8c1f4a7e2d36"
down_revision: str | None = "5e2a8c4d7b19"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = ("time", "time_start", "time_end", "region")
OLD_KINDS = ("time", "time_start", "time_end", "lat", "lon", "region")


def _kinds(values: tuple[str, ...]) -> None:
    """Recreate ``world_field_kind`` with ``values``; the column is cast through text."""
    op.execute("ALTER TYPE world_field_kind RENAME TO world_field_kind_old")
    sa.Enum(*values, name="world_field_kind").create(op.get_bind())
    op.execute(
        "ALTER TABLE world_type_fields ALTER COLUMN field TYPE world_field_kind USING field::text::world_field_kind"
    )
    op.execute("DROP TYPE world_field_kind_old")


def upgrade() -> None:
    op.add_column("ontology_node_types", sa.Column("geo", postgresql.JSONB(), nullable=True))
    op.execute("DELETE FROM world_type_fields WHERE field IN ('lat', 'lon')")
    _kinds(KINDS)


def downgrade() -> None:
    _kinds(OLD_KINDS)
    op.drop_column("ontology_node_types", "geo")
