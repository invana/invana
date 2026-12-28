"""The install keeps its own storage's settings.

``connections.install_storage`` marks the storage the install gives a user, which opens with the engine's settings.
An ``s3`` connection from before starts as null: the engine's next start marks the install's own and deletes the
settings and keys they held (``storage.claim_install_storage``), which needs its settings; until then none opens.

A downgrade deletes the marked connections, as an older engine cannot open one without settings; their files stay in
the store, and an older engine makes each user's default again, on the same folder, at their next sign-in.

Revision ID: 7e2b9c5d1a64
Revises: 4c8e1a7d2f53
Created: 2027-01-05 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7e2b9c5d1a64"
down_revision: str | None = "4c8e1a7d2f53"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("connections", sa.Column("install_storage", sa.Boolean(), nullable=True))
    op.execute("UPDATE connections SET install_storage = false WHERE kind <> 's3'")


def downgrade() -> None:
    op.execute("DELETE FROM connections WHERE install_storage")
    op.drop_column("connections", "install_storage")
