"""A World as a boundary: per-type time and geo fields, a box, include_missing, runs' world_hash, and
properties without a role (Ontology, Block 4c).

Revision ID: 73471d4cb3a4
Revises: 45223c5899e2
Created: 2026-11-23 17:13:19.649000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "73471d4cb3a4"
down_revision: str | None = "45223c5899e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "world_type_fields",
        sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.Uuid(), nullable=False),
        sa.Column(
            "field",
            sa.Enum("time", "time_start", "time_end", "lat", "lon", "region", name="world_field_kind"),
            nullable=False,
        ),
        sa.Column("property", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_world_type_fields_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], name=op.f("fk_world_type_fields_world_id_worlds"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("world_id", "model_id", "type_key", "field", name=op.f("pk_world_type_fields")),
    )
    op.add_column("query_runs", sa.Column("world_hash", sa.Text(), nullable=True))
    op.add_column("worlds", sa.Column("bbox", postgresql.ARRAY(sa.Float()), nullable=True))
    op.add_column("worlds", sa.Column("include_missing", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.alter_column(
        "worlds",
        "window_from",
        existing_type=sa.DATE(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=True,
        postgresql_using="window_from::timestamp AT TIME ZONE 'UTC'",
    )
    op.alter_column(
        "worlds",
        "window_to",
        existing_type=sa.DATE(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=True,
        postgresql_using="window_to::timestamp AT TIME ZONE 'UTC'",
    )
    for table in ("ontology_node_types", "ontology_edge_types"):  # a World picks its fields; properties carry no role
        op.execute(
            f"UPDATE {table} SET properties = (SELECT coalesce(jsonb_agg(p - 'role'), '[]'::jsonb) "
            f"FROM jsonb_array_elements(properties) AS p) WHERE properties::text LIKE '%\"role\"%'"
        )


def downgrade() -> None:
    op.alter_column(
        "worlds",
        "window_to",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DATE(),
        existing_nullable=True,
        postgresql_using="(window_to AT TIME ZONE 'UTC')::date",
    )
    op.alter_column(
        "worlds",
        "window_from",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DATE(),
        existing_nullable=True,
        postgresql_using="(window_from AT TIME ZONE 'UTC')::date",
    )
    op.drop_column("worlds", "include_missing")
    op.drop_column("worlds", "bbox")
    op.drop_column("query_runs", "world_hash")
    op.drop_table("world_type_fields")
    sa.Enum(name="world_field_kind").drop(op.get_bind())
