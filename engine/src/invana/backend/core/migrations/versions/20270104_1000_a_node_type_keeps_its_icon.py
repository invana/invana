"""A node type keeps its icon.

``ontology_type_icons`` holds the icon a node type wears, by the model and the type's lineage key, outside the
model's versions. No row: the type draws the hexagon.

Revision ID: 4c8e1a7d2f53
Revises: 9d4f2b6e8a17
Created: 2027-01-04 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4c8e1a7d2f53"
down_revision: str | None = "9d4f2b6e8a17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_type_icons",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.Uuid(), nullable=False),
        sa.Column("icon", sa.Text(), nullable=False),
        sa.Column("set_by", sa.Uuid(), nullable=True),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_ontology_type_icons_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["set_by"], ["users.id"], name=op.f("fk_ontology_type_icons_set_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("model_id", "type_key", name=op.f("pk_ontology_type_icons")),
    )


def downgrade() -> None:
    op.drop_table("ontology_type_icons")
