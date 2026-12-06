"""A policy remembers the agent it was drafted for, and a query step its rows.

``access_policies.drafted_for``: the agent whose instructions the policy was made from, null when made by hand.
``run_steps.rows``: the rows a query step answered, null for any other kind.

Revision ID: 5e2b7c9d1a63
Revises: 3c1d8e5a7b42
Created: 2026-12-12 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5e2b7c9d1a63"
down_revision: str | None = "3c1d8e5a7b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("access_policies", sa.Column("drafted_for", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_access_policies_drafted_for_agents"),
        "access_policies",
        "agents",
        ["drafted_for"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("run_steps", sa.Column("rows", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("run_steps", "rows")
    op.drop_constraint(op.f("fk_access_policies_drafted_for_agents"), "access_policies", type_="foreignkey")
    op.drop_column("access_policies", "drafted_for")
