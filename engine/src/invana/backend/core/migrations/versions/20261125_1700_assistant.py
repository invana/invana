"""The assistant: ``assistant_sessions``, ``assistant_turns``, ``assistant_proposals``, ``assistant_steps``; the
``answer_questions`` LLM default renamed ``assistant``.

Revision ID: 7c4e2a9b6d13
Revises: 5e9a3c7b1d42
Created: 2026-11-25 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7c4e2a9b6d13"
down_revision: str | None = "5e9a3c7b1d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TURN_STATE = postgresql.ENUM("running", "answered", "stopped", "failed", name="assistant_turn_state")
STEP_STATE = postgresql.ENUM("open", "accepted", "rejected", "stale", name="assistant_step_state")


def upgrade() -> None:
    op.create_table(
        "assistant_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("llm", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name=op.f("fk_assistant_sessions_connection_id_connections"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_assistant_sessions_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_assistant_sessions_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_sessions")),
    )
    op.create_index(op.f("ix_assistant_sessions_graph_id"), "assistant_sessions", ["graph_id"], unique=False)
    op.create_index(op.f("ix_assistant_sessions_user_id"), "assistant_sessions", ["user_id"], unique=False)

    op.create_table(
        "assistant_turns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("blocks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tools", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state", TURN_STATE, nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("took_ms", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["assistant_sessions.id"],
            name=op.f("fk_assistant_turns_session_id_assistant_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_turns")),
        sa.UniqueConstraint("session_id", "n", name=op.f("uq_assistant_turns_session_id_n")),
    )

    op.create_table(
        "assistant_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_assistant_proposals_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["assistant_sessions.id"],
            name=op.f("fk_assistant_proposals_session_id_assistant_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["turn_id"],
            ["assistant_turns.id"],
            name=op.f("fk_assistant_proposals_turn_id_assistant_turns"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_proposals")),
    )
    op.create_index(op.f("ix_assistant_proposals_session_id"), "assistant_proposals", ["session_id"], unique=False)

    op.create_table(
        "assistant_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("target", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("args", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("base", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state", STEP_STATE, nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_assistant_steps_decided_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["assistant_proposals.id"],
            name=op.f("fk_assistant_steps_proposal_id_assistant_proposals"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_steps")),
        sa.UniqueConstraint("proposal_id", "n", name=op.f("uq_assistant_steps_proposal_id_n")),
    )

    op.execute("UPDATE llm_defaults SET job = 'assistant' WHERE job = 'answer_questions'")


def downgrade() -> None:
    op.execute("UPDATE llm_defaults SET job = 'answer_questions' WHERE job = 'assistant'")
    op.drop_table("assistant_steps")
    op.drop_index(op.f("ix_assistant_proposals_session_id"), table_name="assistant_proposals")
    op.drop_table("assistant_proposals")
    op.drop_table("assistant_turns")
    op.drop_index(op.f("ix_assistant_sessions_user_id"), table_name="assistant_sessions")
    op.drop_index(op.f("ix_assistant_sessions_graph_id"), table_name="assistant_sessions")
    op.drop_table("assistant_sessions")
    STEP_STATE.drop(op.get_bind(), checkfirst=True)
    TURN_STATE.drop(op.get_bind(), checkfirst=True)
