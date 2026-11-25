"""``extends`` and ``abstract`` on ``ontology_node_types``: a node type's parent in the same version, and whether it
has nodes of its own.

Revision ID: 9e2c5a7d4b18
Revises: 3b8d1f6a2c47
Created: 2026-11-25 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9e2c5a7d4b18"
down_revision: str | None = "3b8d1f6a2c47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ontology_node_types", sa.Column("extends", sa.Uuid(), nullable=True))
    op.add_column(
        "ontology_node_types", sa.Column("abstract", sa.Boolean(), server_default=sa.text("false"), nullable=False)
    )


def downgrade() -> None:
    op.drop_column("ontology_node_types", "abstract")
    op.drop_column("ontology_node_types", "extends")
