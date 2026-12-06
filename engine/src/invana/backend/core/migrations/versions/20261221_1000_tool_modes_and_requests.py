"""Tool modes and tool requests.

``policy_tools.on`` becomes ``mode`` (``allow`` · ``ask`` · ``deny``): on is ``allow``, off ``deny``. A job may name
one of Invana's own tools, so ``connection_id`` is nullable and the row is unique with nulls not distinct.
``tool_requests`` holds a call waiting for its person under ``ask``; its turn is ``waiting`` and keeps its loop in
``assistant_turns.resume``.

Revision ID: 5e1f0a7c2b94
Revises: 9c9b1ee43fd1
Created: 2026-12-21 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5e1f0a7c2b94"
down_revision: str | None = "9c9b1ee43fd1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MODE = postgresql.ENUM("deny", "ask", "allow", name="policy_tool_mode")
STATE = postgresql.ENUM("pending", "approved", "denied", "expired", name="tool_request_state")
SCOPE = postgresql.ENUM("once", "session", name="tool_request_scope")
UNIQUE = "uq_policy_tools_policy_id_connection_id_tool"


def upgrade() -> None:
    MODE.create(op.get_bind())
    op.add_column("policy_tools", sa.Column("mode", MODE, nullable=True))
    op.execute("UPDATE policy_tools SET mode = CASE WHEN \"on\" THEN 'allow' ELSE 'deny' END::policy_tool_mode")
    op.alter_column("policy_tools", "mode", nullable=False)
    op.drop_column("policy_tools", "on")
    op.alter_column("policy_tools", "connection_id", existing_type=sa.Uuid(), nullable=True)
    op.drop_constraint(UNIQUE, "policy_tools", type_="unique")
    op.create_unique_constraint(
        UNIQUE, "policy_tools", ["policy_id", "connection_id", "tool"], postgresql_nulls_not_distinct=True
    )

    op.execute("ALTER TYPE assistant_turn_state ADD VALUE IF NOT EXISTS 'waiting' AFTER 'running'")
    op.add_column("assistant_turns", sa.Column("resume", sa.LargeBinary(), nullable=True))

    op.create_table(
        "tool_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=True),
        sa.Column("tool", sa.Text(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("arguments", sa.LargeBinary(), nullable=False),
        sa.Column("state", STATE, nullable=False),
        sa.Column("scope", SCOPE, nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["assistant_sessions.id"],
            name=op.f("fk_tool_requests_session_id_assistant_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["turn_id"],
            ["assistant_turns.id"],
            name=op.f("fk_tool_requests_turn_id_assistant_turns"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["step_id"], ["run_steps.id"], name=op.f("fk_tool_requests_step_id_run_steps"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_tool_requests_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_tool_requests_agent_id_agents"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name=op.f("fk_tool_requests_connection_id_connections"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tool_requests")),
    )
    op.create_index(op.f("ix_tool_requests_session_id"), "tool_requests", ["session_id"], unique=False)
    op.create_index(op.f("ix_tool_requests_user_id"), "tool_requests", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_tool_requests_user_id"), table_name="tool_requests")
    op.drop_index(op.f("ix_tool_requests_session_id"), table_name="tool_requests")
    op.drop_table("tool_requests")
    SCOPE.drop(op.get_bind())
    STATE.drop(op.get_bind())

    op.drop_column("assistant_turns", "resume")
    op.execute("UPDATE assistant_turns SET state = 'stopped' WHERE state = 'waiting'")  # an enum value stays

    op.execute("DELETE FROM policy_tools WHERE connection_id IS NULL")
    op.drop_constraint(UNIQUE, "policy_tools", type_="unique")
    op.create_unique_constraint(UNIQUE, "policy_tools", ["policy_id", "connection_id", "tool"])
    op.alter_column("policy_tools", "connection_id", existing_type=sa.Uuid(), nullable=False)
    op.add_column("policy_tools", sa.Column("on", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE policy_tools SET \"on\" = mode = 'allow'")
    op.alter_column("policy_tools", "on", server_default=None)
    op.drop_column("policy_tools", "mode")
    MODE.drop(op.get_bind())
