"""A stand-in names the field it stands for.

``stand_ins`` gains ``target`` (``Model.Type.field``), so a stand-in in a tool call's arguments is swapped back only
when its field is Readable there. No stand-in was minted before this, so the table is emptied rather than filled.

Revision ID: 695d21b52b0b
Revises: c56cfc863a18
Created: 2026-12-18 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "695d21b52b0b"
down_revision: str | None = "c56cfc863a18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DELETE FROM stand_ins")
    op.add_column("stand_ins", sa.Column("target", sa.Text(), nullable=False))


def downgrade() -> None:
    op.drop_column("stand_ins", "target")
