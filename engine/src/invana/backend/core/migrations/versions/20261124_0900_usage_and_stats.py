"""How each connection is used and what it holds (Connection pages, Block 3d).

Tool calls carry their connection, tool, World, duration, outcome and tokens on
``access_events`` and roll up by day into ``usage_daily``; a connection keeps its
last ``stats()``.

Revision ID: 5b1d7e0c9a42
Revises: c3a3443b5868
Created: 2026-11-24 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5b1d7e0c9a42"
down_revision: str | None = "c3a3443b5868"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DELETE FROM access_events WHERE action = 'data_read'")
    op.add_column("access_events", sa.Column("connection_id", sa.Uuid(), nullable=True))
    op.add_column("access_events", sa.Column("tool", sa.Text(), nullable=True))
    op.add_column("access_events", sa.Column("world_id", sa.Uuid(), nullable=True))
    op.add_column("access_events", sa.Column("duration_ms", sa.Integer(), nullable=True))
    op.add_column("access_events", sa.Column("ok", sa.Boolean(), nullable=True))
    op.add_column("access_events", sa.Column("tokens_in", sa.Integer(), nullable=True))
    op.add_column("access_events", sa.Column("tokens_out", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_access_events_connection_id_connections"),
        "access_events",
        "connections",
        ["connection_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_access_events_world_id_worlds"), "access_events", "worlds", ["world_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_access_events_connection_id_occurred_at", "access_events", ["connection_id", "occurred_at"])

    op.create_table(
        "usage_daily",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("tool", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("world_id", sa.Uuid(), nullable=True),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("refused", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("duration_buckets", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("tokens_in", sa.BigInteger(), nullable=False),
        sa.Column("tokens_out", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name=op.f("fk_usage_daily_connection_id_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_usage_daily_user_id_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], name=op.f("fk_usage_daily_world_id_worlds"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usage_daily")),
        sa.UniqueConstraint(
            "day",
            "connection_id",
            "tool",
            "user_id",
            "world_id",
            name="uq_usage_daily_key",
            postgresql_nulls_not_distinct=True,
        ),
    )

    op.add_column("connections", sa.Column("last_stats", postgresql.JSONB(), nullable=True))
    op.add_column("connections", sa.Column("stats_read_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("connections", "stats_read_at")
    op.drop_column("connections", "last_stats")
    op.drop_table("usage_daily")
    op.drop_index("ix_access_events_connection_id_occurred_at", table_name="access_events")
    op.drop_constraint(op.f("fk_access_events_world_id_worlds"), "access_events", type_="foreignkey")
    op.drop_constraint(op.f("fk_access_events_connection_id_connections"), "access_events", type_="foreignkey")
    for column in ("tokens_out", "tokens_in", "ok", "duration_ms", "world_id", "tool", "connection_id"):
        op.drop_column("access_events", column)
