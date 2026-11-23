"""Three roles and a switch per role on each tool (Roles and tools, Block 3).

``user_role`` renames ``member`` to ``analyst`` and gains ``modeller``. ``connections.allowed_tools`` (a list of tool
names) becomes ``tool_access`` (tool name → the roles allowed); the old lists are dropped, so every tool starts at its
defaults.

Revision ID: ef6a787dccf3
Revises: 73471d4cb3a4
Created: 2026-11-23 20:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "ef6a787dccf3"
down_revision: str | None = "73471d4cb3a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE user_role RENAME VALUE 'member' TO 'analyst'")
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'modeller'")
    op.alter_column("connections", "allowed_tools", new_column_name="tool_access")
    op.execute("UPDATE connections SET tool_access = NULL")


def downgrade() -> None:
    op.execute("UPDATE connections SET tool_access = NULL")
    op.alter_column("connections", "tool_access", new_column_name="allowed_tools")
    op.execute("ALTER TABLE users ALTER COLUMN role TYPE text")
    op.execute("DROP TYPE user_role")
    op.execute("CREATE TYPE user_role AS ENUM ('admin', 'member')")
    op.execute("UPDATE users SET role = 'member' WHERE role IN ('analyst', 'modeller')")
    op.execute("ALTER TABLE users ALTER COLUMN role TYPE user_role USING role::user_role")
