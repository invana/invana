"""Stitches between models of one Graph (Ontology, Block 4b).

Revision ID: 0ce89c2d3457
Revises: 510844d43cf5
Created: 2026-11-23 15:22:23.772760
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0ce89c2d3457"
down_revision: str | None = "510844d43cf5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_stitches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Enum("anchor", "relationship", name="ontology_stitch_kind"), nullable=False),
        sa.Column("from_model_id", sa.Uuid(), nullable=False),
        sa.Column("from_type_key", sa.Uuid(), nullable=False),
        sa.Column("to_model_id", sa.Uuid(), nullable=False),
        sa.Column("to_type_key", sa.Uuid(), nullable=False),
        sa.Column("from_property", sa.Text(), nullable=True),
        sa.Column("to_property", sa.Text(), nullable=True),
        sa.Column("match", sa.Enum("exact", "case_insensitive", name="ontology_stitch_match"), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("type", sa.Text(), nullable=True),
        sa.Column("crossable", sa.Boolean(), nullable=False),
        sa.Column("state", sa.Enum("active", "removed", name="ontology_stitch_state"), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_ontology_stitches_created_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["from_model_id"],
            ["ontology_models.id"],
            name=op.f("fk_ontology_stitches_from_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_ontology_stitches_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["to_model_id"],
            ["ontology_models.id"],
            name=op.f("fk_ontology_stitches_to_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ontology_stitches")),
    )
    op.create_index(op.f("ix_ontology_stitches_graph_id"), "ontology_stitches", ["graph_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_ontology_stitches_graph_id"), table_name="ontology_stitches")
    op.drop_table("ontology_stitches")
    for name in ("ontology_stitch_kind", "ontology_stitch_match", "ontology_stitch_state"):
        sa.Enum(name=name).drop(op.get_bind())
