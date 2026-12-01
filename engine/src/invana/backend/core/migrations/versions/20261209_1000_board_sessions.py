"""A board's conversation, its forks and versions, and a fresh sign-in.

``boards.session_id`` is the conversation that made a board; ``assistant_sessions.forked_from`` and
``forked_at_turn`` let a fork read its parent's turns; ``board_versions`` keeps a board's spec after each change, so a
fork at an earlier turn takes the board as it stood then (each board starts with one, its spec as it is);
``refresh_tokens.auth_time`` is when the person last proved who they are, kept by a rotation.

Revision ID: 9b4e2c7a1f30
Revises: 5d1e3a9c7b20
Created: 2026-12-09 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9b4e2c7a1f30"
down_revision: str | None = "5d1e3a9c7b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("boards", sa.Column("session_id", sa.Uuid(), nullable=True))
    op.create_unique_constraint(op.f("uq_boards_session_id"), "boards", ["session_id"])
    op.create_foreign_key(
        op.f("fk_boards_session_id_assistant_sessions"),
        "boards",
        "assistant_sessions",
        ["session_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.add_column("assistant_sessions", sa.Column("forked_from", sa.Uuid(), nullable=True))
    op.add_column("assistant_sessions", sa.Column("forked_at_turn", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_assistant_sessions_forked_from_assistant_sessions"),
        "assistant_sessions",
        "assistant_sessions",
        ["forked_from"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(op.f("ix_assistant_sessions_forked_from"), "assistant_sessions", ["forked_from"])
    op.create_table(
        "board_versions",
        sa.Column("board_id", sa.Uuid(), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["board_id"], ["boards.id"], name=op.f("fk_board_versions_board_id_boards"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_board_versions")),
    )
    op.create_index(op.f("ix_board_versions_board_id"), "board_versions", ["board_id"])
    op.execute(
        "INSERT INTO board_versions (id, board_id, spec, created_at) "
        "SELECT gen_random_uuid(), id, spec, created_at FROM boards"
    )
    op.add_column("refresh_tokens", sa.Column("auth_time", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE refresh_tokens SET auth_time = created_at")
    op.alter_column("refresh_tokens", "auth_time", nullable=False)


def downgrade() -> None:
    op.drop_column("refresh_tokens", "auth_time")
    op.drop_index(op.f("ix_board_versions_board_id"), table_name="board_versions")
    op.drop_table("board_versions")
    op.drop_index(op.f("ix_assistant_sessions_forked_from"), table_name="assistant_sessions")
    op.drop_constraint(
        op.f("fk_assistant_sessions_forked_from_assistant_sessions"), "assistant_sessions", type_="foreignkey"
    )
    op.drop_column("assistant_sessions", "forked_at_turn")
    op.drop_column("assistant_sessions", "forked_from")
    op.drop_constraint(op.f("fk_boards_session_id_assistant_sessions"), "boards", type_="foreignkey")
    op.drop_constraint(op.f("uq_boards_session_id"), "boards", type_="unique")
    op.drop_column("boards", "session_id")
