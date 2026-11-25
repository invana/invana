"""``iri`` on ``ontology_node_types`` and ``ontology_edge_types``: the ontology class or property an import read a type
from, kept so an export writes it back.

Revision ID: 3b8d1f6a2c47
Revises: 7c4e2a9b6d13
Created: 2026-11-25 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3b8d1f6a2c47"
down_revision: str | None = "7c4e2a9b6d13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("ontology_node_types", "ontology_edge_types")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("iri", sa.Text(), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "iri")
