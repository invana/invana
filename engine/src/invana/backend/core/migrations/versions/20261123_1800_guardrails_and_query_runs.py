"""Guardrails, a World's window and regions, and the query log (Ontology, Block 4c).

Revision ID: 45223c5899e2
Revises: 4d8b2e6f1a93
Created: 2026-11-23 16:36:07.975322
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "45223c5899e2"
down_revision: str | None = "4d8b2e6f1a93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_guardrails",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("rule", sa.Enum("never_leaves", "masked", name="ontology_guardrail_rule"), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_ontology_guardrails_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ontology_guardrails")),
    )
    op.create_index(op.f("ix_ontology_guardrails_graph_id"), "ontology_guardrails", ["graph_id"], unique=False)
    op.create_table(
        "query_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("world_id", sa.Uuid(), nullable=True),
        sa.Column("caller_kind", sa.Enum("user", "api_key", "agent", name="query_run_caller_kind"), nullable=False),
        sa.Column("caller_id", sa.Uuid(), nullable=True),
        sa.Column("shape", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("shape_hash", sa.Text(), nullable=False),
        sa.Column("protocol", sa.Text(), nullable=False),
        sa.Column("status", sa.Enum("ok", "refused", "failed", name="query_run_status"), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("took_ms", sa.Double(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_query_runs_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], name=op.f("fk_query_runs_world_id_worlds"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_query_runs")),
    )
    op.create_index("ix_query_runs_graph_id_created_at", "query_runs", ["graph_id", "created_at"], unique=False)
    op.add_column("worlds", sa.Column("window_from", sa.Date(), nullable=True))
    op.add_column("worlds", sa.Column("window_to", sa.Date(), nullable=True))
    op.add_column(
        "worlds", sa.Column("regions", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False)
    )


def downgrade() -> None:
    op.drop_column("worlds", "regions")
    op.drop_column("worlds", "window_to")
    op.drop_column("worlds", "window_from")
    op.drop_index("ix_query_runs_graph_id_created_at", table_name="query_runs")
    op.drop_table("query_runs")
    op.drop_index(op.f("ix_ontology_guardrails_graph_id"), table_name="ontology_guardrails")
    op.drop_table("ontology_guardrails")
    for name in ("ontology_guardrail_rule", "query_run_caller_kind", "query_run_status"):
        sa.Enum(name=name).drop(op.get_bind())
