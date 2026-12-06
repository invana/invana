"""A conversation from before agents is the person's Assistant's.

``assistant_sessions.agent_id`` is null for a conversation from before agents and for a run of a deleted agent. One
made before the person's Assistant existed can only be the Assistant's, as no other agent of theirs did either; those
are given it, so they count as its runs. The rest stay null and read "agent deleted".

Revision ID: 9c2e5a7d4b18
Revises: 3d8f1b6a2c47
Created: 2026-12-15 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "9c2e5a7d4b18"
down_revision: str | None = "3d8f1b6a2c47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE assistant_sessions s SET agent_id = a.id
        FROM agents a
        WHERE a.user_id = s.user_id AND a.builtin AND s.agent_id IS NULL AND s.created_at < a.created_at
        """
    )


def downgrade() -> None:
    """Nothing to undo: the Assistant was always the one running them."""
