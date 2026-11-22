"""The access record (Access, Block 2c).

Revision ID: 7f1b8e6d2386
Revises: 2ce74f3b87e2
Created: 2026-11-22 17:16:16.528491
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7f1b8e6d2386"
down_revision: str | None = "2ce74f3b87e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "access_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("outcome", sa.Enum("allowed", "denied", name="access_outcome"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("username", sa.Text(), nullable=True),
        sa.Column("via", sa.Text(), nullable=True),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("ip", sa.Text(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_access_events_user_id_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_events")),
    )
    op.create_index(op.f("ix_access_events_action"), "access_events", ["action"], unique=False)
    op.create_index(op.f("ix_access_events_user_id"), "access_events", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_access_events_user_id"), table_name="access_events")
    op.drop_index(op.f("ix_access_events_action"), table_name="access_events")
    op.drop_table("access_events")
    sa.Enum(name="access_outcome").drop(op.get_bind())
