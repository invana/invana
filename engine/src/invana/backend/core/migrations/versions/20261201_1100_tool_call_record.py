"""``access_events`` records a call's error and its conversation, with the indexes Tool calls reads by.

Revision ID: 2f6a9c1d8e35
Revises: 7d2b5a8e0c14
Created: 2026-12-01 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2f6a9c1d8e35"
down_revision: str | None = "7d2b5a8e0c14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("access_events", sa.Column("error", sa.Text(), nullable=True))
    op.add_column("access_events", sa.Column("session_id", sa.Uuid(), nullable=True))
    op.add_column("access_events", sa.Column("turn_n", sa.Integer(), nullable=True))
    op.add_column("access_events", sa.Column("step_n", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_access_events_session_id_assistant_sessions",
        "access_events",
        "assistant_sessions",
        ["session_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_access_events_action_occurred_at", "access_events", ["action", "occurred_at"])
    op.create_index(
        "ix_access_events_connection_id_ok_occurred_at", "access_events", ["connection_id", "ok", "occurred_at"]
    )
    op.create_index("ix_access_events_occurred_at", "access_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_access_events_occurred_at", "access_events")
    op.drop_index("ix_access_events_connection_id_ok_occurred_at", "access_events")
    op.drop_index("ix_access_events_action_occurred_at", "access_events")
    op.drop_constraint("fk_access_events_session_id_assistant_sessions", "access_events", type_="foreignkey")
    for column in ("step_n", "turn_n", "session_id", "error"):
        op.drop_column("access_events", column)
