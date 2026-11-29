"""Conformance: ``ontology_conformance``, the last count of each rule on each node type of an active version, and the
Graph's total on ``graphs.breaking`` with when it was checked. Nothing is filled in: the first check counts.

Revision ID: be25eb8cffc4
Revises: 19c898fb77a3
Created: 2026-12-07 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "be25eb8cffc4"
down_revision: str | None = "19c898fb77a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_conformance",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.Uuid(), nullable=False),
        sa.Column("property", sa.Text(), nullable=False),
        sa.Column("rule", sa.Text(), nullable=False),
        sa.Column("breaking", sa.Integer(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_ontology_conformance_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("model_id", "type_key", "property", "rule", name=op.f("pk_ontology_conformance")),
    )
    op.add_column("graphs", sa.Column("breaking", sa.Integer(), nullable=True))
    op.add_column("graphs", sa.Column("breaking_checked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("graphs", "breaking_checked_at")
    op.drop_column("graphs", "breaking")
    op.drop_table("ontology_conformance")
