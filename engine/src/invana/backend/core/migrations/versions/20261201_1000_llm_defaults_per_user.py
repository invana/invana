"""``llm_defaults`` is per person: a default LLM per job and user.

Each install-wide row goes to the person who set it; one with no such person is dropped.

Revision ID: 7d2b5a8e0c14
Revises: 4c8d2e6f1a93
Created: 2026-12-01 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d2b5a8e0c14"
down_revision: str | None = "4c8d2e6f1a93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("llm_defaults", sa.Column("user_id", sa.Uuid(), nullable=True))
    op.execute("UPDATE llm_defaults SET user_id = changed_by")
    op.execute("DELETE FROM llm_defaults WHERE user_id IS NULL")
    op.drop_constraint("pk_llm_defaults", "llm_defaults", type_="primary")
    op.alter_column("llm_defaults", "user_id", nullable=False)
    op.create_primary_key("pk_llm_defaults", "llm_defaults", ["user_id", "job"])
    op.create_foreign_key("llm_defaults_user_id_fkey", "llm_defaults", "users", ["user_id"], ["id"], ondelete="CASCADE")
    op.drop_column("llm_defaults", "changed_by")


def downgrade() -> None:
    op.add_column("llm_defaults", sa.Column("changed_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")))
    op.execute("UPDATE llm_defaults SET changed_by = user_id")
    op.execute("DELETE FROM llm_defaults a USING llm_defaults b WHERE a.job = b.job AND a.ctid < b.ctid")
    op.drop_constraint("llm_defaults_user_id_fkey", "llm_defaults", type_="foreignkey")
    op.drop_constraint("pk_llm_defaults", "llm_defaults", type_="primary")
    op.create_primary_key("pk_llm_defaults", "llm_defaults", ["job"])
    op.drop_column("llm_defaults", "user_id")
