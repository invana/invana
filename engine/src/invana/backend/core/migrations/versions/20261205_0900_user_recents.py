"""What each person opened, item by item, so search opens on their recent work.

Adds ``user_recents``: one row per person, Graph and item, written with each place; the 50 newest unpinned are
kept. It reuses the ``place_area`` and ``place_section`` types of ``user_places``. Recent work starts with the next
place put: nothing is copied from ``user_places``, which keeps only the last place per Graph.

Revision ID: 5d2b8e7f1c34
Revises: 3a7e5c1d9b20
Created: 2026-12-05 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5d2b8e7f1c34"
down_revision: str | None = "3a7e5c1d9b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    area = postgresql.ENUM(name="place_area", create_type=False)
    section = postgresql.ENUM(name="place_section", create_type=False)
    op.create_table(
        "user_recents",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("graph_id", sa.Uuid(), sa.ForeignKey("graphs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("item", sa.Text(), primary_key=True),
        sa.Column("area", area, nullable=False),
        sa.Column("section", section, nullable=False),
        sa.Column("board_id", sa.Uuid(), sa.ForeignKey("boards.id", ondelete="SET NULL"), nullable=True),
        sa.Column("model_id", sa.Uuid(), sa.ForeignKey("ontology_models.id", ondelete="SET NULL"), nullable=True),
        sa.Column("type_key", sa.Uuid(), nullable=True),
        sa.Column("record_key", sa.Text(), nullable=True),
        sa.Column("load_id", sa.Uuid(), sa.ForeignKey("loads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("world_id", sa.Uuid(), sa.ForeignKey("worlds.id", ondelete="SET NULL"), nullable=True),
        sa.Column("pinned", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_user_recents_user_id_opened_at", "user_recents", ["user_id", sa.text("opened_at DESC")])


def downgrade() -> None:
    op.drop_index("ix_user_recents_user_id_opened_at", table_name="user_recents")
    op.drop_table("user_recents")
