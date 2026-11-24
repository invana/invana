"""Tools are verbs on a resource: ``browse_nodes`` becomes ``read_records`` (Roles and tools).

A tool's role switches, its recorded calls and its daily usage are stored under its
name, so the rename moves all three; nothing else changes.

Revision ID: 4c8e1a6d2f90
Revises: 9b4e2d7a1c38
Created: 2026-11-25 09:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "4c8e1a6d2f90"
down_revision: str | None = "9b4e2d7a1c38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rename(old: str, new: str) -> None:
    op.execute(
        f"""
        UPDATE connections
        SET tool_access = (tool_access - '{old}') || jsonb_build_object('{new}', tool_access -> '{old}')
        WHERE tool_access ? '{old}'
        """
    )
    op.execute(f"UPDATE access_events SET tool = '{new}' WHERE tool = '{old}'")
    op.execute(f"UPDATE usage_daily SET tool = '{new}' WHERE tool = '{old}'")


def upgrade() -> None:
    _rename("browse_nodes", "read_records")


def downgrade() -> None:
    _rename("read_records", "browse_nodes")
