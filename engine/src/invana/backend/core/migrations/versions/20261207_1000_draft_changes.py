"""A draft's edits: ``ontology_draft_changes``, one row per difference an edit made, with who made it and the
proposal whose accepted step made it. The rows stay with the version once it is published. Drafts edited before this
have no rows; nothing is filled in.

Revision ID: 4f1aa7cc99b1
Revises: a31505284a5b
Created: 2026-12-07 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "4f1aa7cc99b1"
down_revision: str | None = "a31505284a5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_draft_changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("op", sa.Enum("add", "change", "remove", "adopt", "import", name="draft_change_op"), nullable=False),
        sa.Column(
            "kind", sa.Enum("node_type", "edge_type", "property", "model", name="draft_change_kind"), nullable=False
        ),
        sa.Column("target_key", sa.Uuid(), nullable=True),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("actor_kind", sa.Enum("user", "api_key", "agent", name="draft_change_actor_kind"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("proposal_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["ontology_model_versions.id"],
            name=op.f("fk_ontology_draft_changes_version_id_ontology_model_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ontology_draft_changes")),
    )
    op.create_index(
        op.f("ix_ontology_draft_changes_version_id"), "ontology_draft_changes", ["version_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_ontology_draft_changes_version_id"), table_name="ontology_draft_changes")
    op.drop_table("ontology_draft_changes")
    for name in ("draft_change_op", "draft_change_kind", "draft_change_actor_kind"):
        sa.Enum(name=name).drop(op.get_bind())
