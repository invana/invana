"""MCP tool calls, counted per credential.

``mcp_calls`` holds one row per ``tools/call`` an MCP client made, under its credential, so the per-minute limit is
one count for every engine process. A credential's rows past the minute are deleted as it calls again.

Revision ID: 3b8e5d2f7a61
Revises: 7d2a6c1e9f30
Created: 2026-12-23 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3b8e5d2f7a61"
down_revision: str | None = "7d2a6c1e9f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mcp_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("credential", sa.Text(), nullable=False),
        sa.Column("called_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mcp_calls")),
    )
    op.create_index("ix_mcp_calls_credential_called_at", "mcp_calls", ["credential", "called_at"])


def downgrade() -> None:
    op.drop_index("ix_mcp_calls_credential_called_at", table_name="mcp_calls")
    op.drop_table("mcp_calls")
