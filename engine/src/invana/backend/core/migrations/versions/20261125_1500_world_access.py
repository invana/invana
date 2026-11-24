"""Who may use a World: ``world_access``, one grant to a role or a user; every Graph's default World granted to
analysts and modellers.

Revision ID: 5e9a3c7b1d42
Revises: 8d2f6a4c1e57
Created: 2026-11-25 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5e9a3c7b1d42"
down_revision: str | None = "8d2f6a4c1e57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "world_access",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("world_id", sa.Uuid(), nullable=True),
        sa.Column(
            "role",
            postgresql.ENUM("analyst", "modeller", "admin", name="user_role", create_type=False),
            nullable=True,
        ),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint("(role IS NULL) <> (user_id IS NULL)", name=op.f("ck_world_access_one_grantee")),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_world_access_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_world_access_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], name=op.f("fk_world_access_world_id_worlds"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_world_access")),
        sa.UniqueConstraint(
            "graph_id",
            "world_id",
            "role",
            "user_id",
            name=op.f("uq_world_access_graph_id_world_id_role_user_id"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(op.f("ix_world_access_graph_id"), "world_access", ["graph_id"], unique=False)
    op.execute(
        "INSERT INTO world_access (id, graph_id, world_id, role) "
        "SELECT gen_random_uuid(), g.id, NULL, r.role::user_role "
        "FROM graphs g CROSS JOIN (VALUES ('analyst'), ('modeller')) AS r(role)"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_world_access_graph_id"), table_name="world_access")
    op.drop_table("world_access")
