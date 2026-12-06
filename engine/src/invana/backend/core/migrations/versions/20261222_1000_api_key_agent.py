"""The agent an API key acts as.

``api_keys.agent_id``: the agent an MCP client signed in with the key runs as, under its job; null, the key cannot use
``/mcp``. Deleting the agent sets it null.

Revision ID: 7d2a6c1e9f30
Revises: 5e1f0a7c2b94
Created: 2026-12-22 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d2a6c1e9f30"
down_revision: str | None = "5e1f0a7c2b94"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FK = "fk_api_keys_agent_id_agents"


def upgrade() -> None:
    op.add_column("api_keys", sa.Column("agent_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f(FK), "api_keys", "agents", ["agent_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint(op.f(FK), "api_keys", type_="foreignkey")
    op.drop_column("api_keys", "agent_id")
