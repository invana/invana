"""``user_places`` and ``board_reads`` for Home; a draft's ``edited_at`` and ``changes``.

Revision ID: 6d4b2f8a1e93
Revises: 8c1f4a7e2d36
Created: 2026-11-29 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6d4b2f8a1e93"
down_revision: str | None = "8c1f4a7e2d36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AREAS = ("explore", "model")
SECTIONS = (
    "explore",
    "board",
    "global_model",
    "database",
    "guardrails",
    "model",
    "type",
    "records",
    "type_records",
    "record",
    "loads",
    "load",
    "world",
)


def upgrade() -> None:
    op.create_table(
        "user_places",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("area", sa.Enum(*AREAS, name="place_area"), nullable=False),
        sa.Column("section", sa.Enum(*SECTIONS, name="place_section"), nullable=False),
        sa.Column("board_id", sa.Uuid(), nullable=True),
        sa.Column("model_id", sa.Uuid(), nullable=True),
        sa.Column("type_key", sa.Uuid(), nullable=True),
        sa.Column("record_key", sa.Text(), nullable=True),
        sa.Column("load_id", sa.Uuid(), nullable=True),
        sa.Column("world_id", sa.Uuid(), nullable=True),
        sa.Column("visited_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_user_places_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_user_places_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["board_id"], ["boards.id"], name=op.f("fk_user_places_board_id_boards"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_user_places_model_id_ontology_models"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["load_id"], ["loads.id"], name=op.f("fk_user_places_load_id_loads"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], name=op.f("fk_user_places_world_id_worlds"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("user_id", "graph_id", name=op.f("pk_user_places")),
    )
    op.create_table(
        "board_reads",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("board_id", sa.Uuid(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("world_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_board_reads_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["board_id"], ["boards.id"], name=op.f("fk_board_reads_board_id_boards"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], name=op.f("fk_board_reads_world_id_worlds"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("user_id", "board_id", name=op.f("pk_board_reads")),
    )
    op.add_column("ontology_model_versions", sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "ontology_model_versions", sa.Column("changes", sa.Integer(), server_default=sa.text("0"), nullable=False)
    )


def downgrade() -> None:
    op.drop_column("ontology_model_versions", "changes")
    op.drop_column("ontology_model_versions", "edited_at")
    op.drop_table("board_reads")
    op.drop_table("user_places")
    sa.Enum(name="place_section").drop(op.get_bind())
    sa.Enum(name="place_area").drop(op.get_bind())
