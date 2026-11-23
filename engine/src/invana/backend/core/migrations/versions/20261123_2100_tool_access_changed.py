"""Who last changed a connection's tool switches, and when (Roles and tools, Block 3).

Revision ID: c3a3443b5868
Revises: ef6a787dccf3
Created: 2026-11-23 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3a3443b5868"
down_revision: str | None = "ef6a787dccf3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("connections", sa.Column("tool_access_changed_by", sa.Uuid(), nullable=True))
    op.add_column("connections", sa.Column("tool_access_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_connections_tool_access_changed_by_users"),
        "connections",
        "users",
        ["tool_access_changed_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_connections_tool_access_changed_by_users"), "connections", type_="foreignkey")
    op.drop_column("connections", "tool_access_changed_at")
    op.drop_column("connections", "tool_access_changed_by")
