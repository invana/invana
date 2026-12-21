"""A model drafted from the data keeps what it read and why it chose each type and property.

``ontology_model_versions.drafted`` holds the drafted record of a v1 drafted from the data: the labels and
relationship types read, the nodes counted, the types made and each choice with its reason. Null on every other
version, and on versions drafted before it.

Revision ID: 5e2a9c4f7b13
Revises: 3c9e5b7a2d41
Created: 2027-01-01 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5e2a9c4f7b13"
down_revision: str | None = "3c9e5b7a2d41"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ontology_model_versions", sa.Column("drafted", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("ontology_model_versions", "drafted")
