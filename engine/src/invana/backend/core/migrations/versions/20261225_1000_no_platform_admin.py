"""Invana has no privileged user: ``users.is_platform_admin`` goes.

An extension that names platform admins keeps them in a table of its own. A downgrade brings the column back with
every user off it.

Revision ID: 5d1e7b3a9c42
Revises: 8f4c2a9d1e57
Created: 2026-12-25 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d1e7b3a9c42"
down_revision: str | None = "8f4c2a9d1e57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("users", "is_platform_admin")


def downgrade() -> None:
    op.add_column("users", sa.Column("is_platform_admin", sa.Boolean(), server_default=sa.false(), nullable=False))
