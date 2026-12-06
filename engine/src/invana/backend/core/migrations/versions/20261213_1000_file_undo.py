"""What a path held before an agent's write, so the person can undo it.

``file_undo``: one row per sent ``file_write`` step, the previous bytes encrypted (null for a new file) and the
digest of what was written; dropped after 30 days.

Revision ID: 7a4c2e8f9b15
Revises: 5e2b7c9d1a63
Created: 2026-12-13 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7a4c2e8f9b15"
down_revision: str | None = "5e2b7c9d1a63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "file_undo",
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("before", sa.LargeBinary(), nullable=True),
        sa.Column("after_digest", sa.Text(), nullable=False),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["step_id"], ["run_steps.id"], name=op.f("fk_file_undo_step_id_run_steps"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("step_id", name=op.f("pk_file_undo")),
    )


def downgrade() -> None:
    op.drop_table("file_undo")
