"""Drift counts on Graphs and models, from the last drift check (Ontology, Block 4b).

Revision ID: 510844d43cf5
Revises: ea36c9daf5d5
Created: 2026-11-23 14:59:21.546053
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "510844d43cf5"
down_revision: str | None = "ea36c9daf5d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("graphs", sa.Column("drift", sa.Integer(), nullable=True))
    op.add_column("graphs", sa.Column("drift_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("ontology_models", sa.Column("drift", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("ontology_models", "drift")
    op.drop_column("graphs", "drift_checked_at")
    op.drop_column("graphs", "drift")
