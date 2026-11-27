"""Every user owns what they create; no user has a role, and no tool or LLM switch names one.

Adds ``connections.owner_id`` (from ``created_by``; a connection with no creator goes to the first user, and is
dropped when there is no user) and ``graphs.owner_id`` (its connection's owner), makes a connection's name unique per
owner, and moves ``storage`` to one row per user. ``users.role``, the ``user_role`` type and ``world_access`` go;
``users.is_platform_admin`` is added, set for every user who was an ``admin``. ``connections.tool_access`` becomes
tool → on or off and ``llm_access`` keeps only ``in_use``. Adds ``users.must_change_password`` and
``username_history``.

Revision ID: 5b7e2c9a4d18
Revises: 2f6a9c1d8e35
Created: 2026-12-02 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5b7e2c9a4d18"
down_revision: str | None = "2f6a9c1d8e35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("must_change_password", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("users", sa.Column("is_platform_admin", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.execute("UPDATE users SET is_platform_admin = true WHERE role = 'admin'")  # read before the role goes
    op.create_table(
        "username_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_username_history_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_username_history")),
        sa.UniqueConstraint("username", name=op.f("uq_username_history_username")),
    )

    # connections: an owner each, a name unique per owner
    op.add_column("connections", sa.Column("owner_id", sa.Uuid(), nullable=True))
    op.execute("UPDATE connections SET owner_id = created_by")
    op.execute(
        "UPDATE connections SET owner_id = (SELECT id FROM users ORDER BY created_at LIMIT 1) WHERE owner_id IS NULL"
    )
    op.execute("DELETE FROM connections WHERE owner_id IS NULL")
    op.alter_column("connections", "owner_id", nullable=False)
    op.create_foreign_key(
        op.f("fk_connections_owner_id_users"), "connections", "users", ["owner_id"], ["id"], ondelete="CASCADE"
    )
    op.drop_constraint(op.f("fk_connections_created_by_users"), "connections", type_="foreignkey")
    op.drop_column("connections", "created_by")
    op.drop_constraint(op.f("uq_connections_name"), "connections", type_="unique")
    op.create_unique_constraint(op.f("uq_connections_owner_id_name"), "connections", ["owner_id", "name"])

    # graphs: owned like their connection
    op.add_column("graphs", sa.Column("owner_id", sa.Uuid(), nullable=True))
    op.execute("UPDATE graphs SET owner_id = (SELECT owner_id FROM connections WHERE connections.id = connection_id)")
    op.alter_column("graphs", "owner_id", nullable=False)
    op.create_foreign_key(op.f("fk_graphs_owner_id_users"), "graphs", "users", ["owner_id"], ["id"], ondelete="CASCADE")

    # one on/off per tool, one in_use per LLM
    op.execute(
        "UPDATE connections SET tool_access = (SELECT jsonb_object_agg(k, jsonb_array_length(v) > 0) "
        "FROM jsonb_each(tool_access) AS e(k, v)) WHERE tool_access IS NOT NULL"
    )
    op.execute(
        "UPDATE connections SET llm_access = (SELECT jsonb_object_agg(k, v - 'roles') "
        "FROM jsonb_each(llm_access) AS e(k, v)) WHERE llm_access IS NOT NULL"
    )

    # storage: one pick per user
    op.execute(
        "CREATE TEMP TABLE _storage AS SELECT c.owner_id AS user_id, s.connection_id "
        "FROM storage s JOIN connections c ON c.id = s.connection_id"
    )
    op.drop_table("storage")
    op.create_table(
        "storage",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_storage_user_id_users"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["connection_id"], ["connections.id"], name=op.f("fk_storage_connection_id_connections"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_storage")),
    )
    op.execute("INSERT INTO storage (user_id, connection_id) SELECT user_id, connection_id FROM _storage")
    op.execute("DROP TABLE _storage")

    # roles
    op.drop_table("world_access")
    op.drop_column("users", "role")
    op.execute("DROP TYPE user_role")


def downgrade() -> None:
    raise NotImplementedError("Roles, platform admin and shared ownership are gone for good; restore a backup.")
