"""Status and tags: ``status`` and ``tags`` on node and edge types (a property's ride in its JSON), and
``loads.warnings``, the deprecated type or properties a load writes. Every type starts ``approved``, untagged.

Revision ID: 5d1e3a9c7b20
Revises: be25eb8cffc4
Created: 2026-12-08 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5d1e3a9c7b20"
down_revision: str | None = "be25eb8cffc4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUS = postgresql.ENUM("proposed", "approved", "deprecated", name="ontology_status", create_type=False)
TYPES = ("ontology_node_types", "ontology_edge_types")


def upgrade() -> None:
    STATUS.create(op.get_bind(), checkfirst=True)
    for table in TYPES:
        op.add_column(table, sa.Column("status", STATUS, server_default="approved", nullable=False))
        op.add_column(table, sa.Column("tags", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False))
    op.add_column("loads", sa.Column("warnings", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False))


def downgrade() -> None:
    op.drop_column("loads", "warnings")
    for table in TYPES:
        op.drop_column(table, "tags")
        op.drop_column(table, "status")
    STATUS.drop(op.get_bind(), checkfirst=True)
