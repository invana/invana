"""Graphs, and versioned models with their node and edge types (Ontology, Block 4a).

Revision ID: ea36c9daf5d5
Revises: 2e9581e6f0c2
Created: 2026-11-23 13:28:05.798378
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "ea36c9daf5d5"
down_revision: str | None = "2e9581e6f0c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graphs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"], ["connections.id"], name=op.f("fk_graphs_connection_id_connections"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_graphs")),
        sa.UniqueConstraint("connection_id", name=op.f("uq_graphs_connection_id")),
        sa.UniqueConstraint("name", name=op.f("uq_graphs_name")),
    )
    op.create_table(
        "ontology_models",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_ontology_models_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ontology_models")),
        sa.UniqueConstraint("graph_id", "name", name=op.f("uq_ontology_models_graph_id_name")),
    )
    op.create_index(op.f("ix_ontology_models_graph_id"), "ontology_models", ["graph_id"], unique=False)
    op.create_table(
        "ontology_model_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("state", sa.Enum("draft", "active", "retired", name="ontology_version_state"), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_ontology_model_versions_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["published_by"],
            ["users.id"],
            name=op.f("fk_ontology_model_versions_published_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ontology_model_versions")),
        sa.UniqueConstraint("model_id", "number", name=op.f("uq_ontology_model_versions_model_id_number")),
    )
    op.create_index(op.f("ix_ontology_model_versions_model_id"), "ontology_model_versions", ["model_id"], unique=False)
    op.create_index(
        "uq_ontology_model_versions_one_active",
        "ontology_model_versions",
        ["model_id"],
        unique=True,
        postgresql_where=sa.text("state = 'active'"),
    )
    op.create_index(
        "uq_ontology_model_versions_one_draft",
        "ontology_model_versions",
        ["model_id"],
        unique=True,
        postgresql_where=sa.text("state = 'draft'"),
    )
    op.create_table(
        "ontology_edge_types",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=True),
        sa.Column("source_key", sa.Uuid(), nullable=False),
        sa.Column("target_key", sa.Uuid(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("properties", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["ontology_model_versions.id"],
            name=op.f("fk_ontology_edge_types_version_id_ontology_model_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ontology_edge_types")),
        sa.UniqueConstraint("version_id", "key", name=op.f("uq_ontology_edge_types_version_id_key")),
        sa.UniqueConstraint("version_id", "name", name=op.f("uq_ontology_edge_types_version_id_name")),
    )
    op.create_index(op.f("ix_ontology_edge_types_version_id"), "ontology_edge_types", ["version_id"], unique=False)
    op.create_table(
        "ontology_node_types",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("properties", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["ontology_model_versions.id"],
            name=op.f("fk_ontology_node_types_version_id_ontology_model_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ontology_node_types")),
        sa.UniqueConstraint("version_id", "key", name=op.f("uq_ontology_node_types_version_id_key")),
        sa.UniqueConstraint("version_id", "name", name=op.f("uq_ontology_node_types_version_id_name")),
    )
    op.create_index(op.f("ix_ontology_node_types_version_id"), "ontology_node_types", ["version_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_ontology_node_types_version_id"), table_name="ontology_node_types")
    op.drop_table("ontology_node_types")
    op.drop_index(op.f("ix_ontology_edge_types_version_id"), table_name="ontology_edge_types")
    op.drop_table("ontology_edge_types")
    op.drop_index(
        "uq_ontology_model_versions_one_draft",
        table_name="ontology_model_versions",
        postgresql_where=sa.text("state = 'draft'"),
    )
    op.drop_index(
        "uq_ontology_model_versions_one_active",
        table_name="ontology_model_versions",
        postgresql_where=sa.text("state = 'active'"),
    )
    op.drop_index(op.f("ix_ontology_model_versions_model_id"), table_name="ontology_model_versions")
    op.drop_table("ontology_model_versions")
    op.drop_index(op.f("ix_ontology_models_graph_id"), table_name="ontology_models")
    op.drop_table("ontology_models")
    op.drop_table("graphs")
    sa.Enum(name="ontology_version_state").drop(op.get_bind(), checkfirst=True)
