"""LLM providers: each connection's LLM switches, the default LLM per job, and the LLM on every call (3e).

Revision ID: 9b4e2d7a1c38
Revises: 3e6a9c1f0b57
Created: 2026-11-24 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9b4e2d7a1c38"
down_revision: str | None = "3e6a9c1f0b57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KEY = ["day", "connection_id", "tool", "dataset", "user_id", "world_id"]


def upgrade() -> None:
    op.add_column("connections", sa.Column("llm_access", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("access_events", sa.Column("llm", sa.Text(), nullable=True))
    op.add_column("usage_daily", sa.Column("llm", sa.Text(), nullable=True))
    op.drop_constraint("uq_usage_daily_key", "usage_daily", type_="unique")
    op.create_unique_constraint(
        "uq_usage_daily_key", "usage_daily", [*KEY[:4], "llm", *KEY[4:]], postgresql_nulls_not_distinct=True
    )
    op.create_table(
        "llm_defaults",
        sa.Column("job", sa.Text(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("llm", sa.Text(), nullable=False),
        sa.Column("changed_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name=op.f("fk_llm_defaults_connection_id_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"], ["users.id"], name=op.f("fk_llm_defaults_changed_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("job", name=op.f("pk_llm_defaults")),
    )


def downgrade() -> None:
    op.drop_table("llm_defaults")
    op.drop_constraint("uq_usage_daily_key", "usage_daily", type_="unique")
    op.execute("DELETE FROM usage_daily WHERE llm IS NOT NULL")
    op.create_unique_constraint("uq_usage_daily_key", "usage_daily", KEY, postgresql_nulls_not_distinct=True)
    op.drop_column("usage_daily", "llm")
    op.drop_column("access_events", "llm")
    op.drop_column("connections", "llm_access")
