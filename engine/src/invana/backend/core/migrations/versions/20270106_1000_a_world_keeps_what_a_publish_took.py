"""A World keeps what a publish took from it.

``world_losses`` holds, by lineage key, each filter a publish took from a node type a World shows: a place its area
was read from, or a condition, field or hiding the type no longer inherits. That World refuses reads until that part
of it changes. It starts empty, so check each World against its models after upgrading.

Revision ID: 7b3d9e5a1c64
Revises: 7e2b9c5d1a64
Created: 2027-01-06 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b3d9e5a1c64"
down_revision: str | None = "7e2b9c5d1a64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "world_losses",
        sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.Uuid(), nullable=False),
        sa.Column(
            "kind", sa.Enum("place", "condition", "time", "region", "hidden", name="world_loss_kind"), nullable=False
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("source_key", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_world_losses_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], name=op.f("fk_world_losses_world_id_worlds"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("world_id", "model_id", "type_key", "kind", "name", name=op.f("pk_world_losses")),
    )


def downgrade() -> None:
    op.drop_table("world_losses")
    sa.Enum(name="world_loss_kind").drop(op.get_bind())
