"""A model version keeps who made it.

``ontology_model_versions.created_by`` is the user who started the draft, created the model, imported it or
drafted it from the data. Null on versions made before it was kept.

Revision ID: 9d4f2b6e8a17
Revises: 7b1d3f5a9c28
Created: 2027-01-03 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9d4f2b6e8a17"
down_revision: str | None = "7b1d3f5a9c28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ontology_model_versions", sa.Column("created_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_ontology_model_versions_created_by_users"),
        "ontology_model_versions",
        "users",
        ["created_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_ontology_model_versions_created_by_users"), "ontology_model_versions", type_="foreignkey"
    )
    op.drop_column("ontology_model_versions", "created_by")
