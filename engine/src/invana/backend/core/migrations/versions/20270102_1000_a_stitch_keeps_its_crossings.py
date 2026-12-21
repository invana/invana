"""A stitch keeps how many edges or nodes it crosses, and when they were counted.

``ontology_stitches.crossings`` is a relationship's edges of its type between the two labels at the last count,
and ``counted_at`` when that was. Both are null until counted, and stay null on stitches declared before it.

Revision ID: 7b1d3f5a9c28
Revises: 5e2a9c4f7b13
Created: 2027-01-02 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b1d3f5a9c28"
down_revision: str | None = "5e2a9c4f7b13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ontology_stitches", sa.Column("crossings", sa.Integer(), nullable=True))
    op.add_column("ontology_stitches", sa.Column("counted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("ontology_stitches", "counted_at")
    op.drop_column("ontology_stitches", "crossings")
