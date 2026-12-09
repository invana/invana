"""A World's conditions, one per type (``world_type_conditions``), and its neighbourhood (``worlds.neighbourhood``).

Revision ID: 61b71e37f1ea
Revises: 4e8a1c6d2b90
Created: 2026-12-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "61b71e37f1ea"
down_revision: str | None = "4e8a1c6d2b90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "world_type_conditions",
        sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.Uuid(), nullable=False),
        sa.Column("condition", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_world_type_conditions_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], name=op.f("fk_world_type_conditions_world_id_worlds"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("world_id", "model_id", "type_key", name=op.f("pk_world_type_conditions")),
    )
    op.add_column("worlds", sa.Column("neighbourhood", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("worlds", "neighbourhood")
    op.drop_table("world_type_conditions")
