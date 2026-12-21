"""A model keeps a hue of its own, and a drift check stores the labels no model declares.

``ontology_models.hue`` (1 to 8) is the model's slot in the theme's categorical ramp; models made before it get theirs
in the order they were made, per Graph, cycling past eight. ``graphs.undeclared`` holds ``[{label, count}]`` from the
last drift check, null until the next one.

Revision ID: 3c9e5b7a2d41
Revises: 8d3f2a6c1e57
Created: 2026-12-31 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3c9e5b7a2d41"
down_revision: str | None = "8d3f2a6c1e57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ontology_models", sa.Column("hue", sa.Integer(), nullable=True))
    op.execute(
        """
        UPDATE ontology_models AS m SET hue = ((r.n - 1) % 8) + 1
        FROM (
            SELECT id, row_number() OVER (PARTITION BY graph_id ORDER BY created_at, id) AS n FROM ontology_models
        ) AS r
        WHERE m.id = r.id
        """
    )
    op.alter_column("ontology_models", "hue", nullable=False)
    op.add_column("graphs", sa.Column("undeclared", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("graphs", "undeclared")
    op.drop_column("ontology_models", "hue")
