"""Loads and their log: what each load wrote, value by value, and what it refused (Graph Data).

Revision ID: 5e8b3d1a7c26
Revises: 7a2c5e9b1d64
Created: 2026-11-25 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5e8b3d1a7c26"
down_revision: str | None = "7a2c5e9b1d64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "loads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.Uuid(), nullable=False),
        sa.Column("type_kind", sa.Enum("node", "edge", name="load_type_kind"), nullable=False),
        sa.Column("how", sa.Enum("upload", "connection", "hand", "undo", name="load_how"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("dataset", sa.Text(), nullable=True),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("file_bytes", sa.BigInteger(), nullable=True),
        sa.Column("file_format", sa.Enum("csv", "json", "jsonl", name="load_file_format"), nullable=True),
        sa.Column("mapping", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "state",
            sa.Enum("draft", "running", "written", "partly", "failed", "undone", name="load_state"),
            nullable=False,
        ),
        sa.Column("rows", sa.Integer(), nullable=True),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.Column("updated", sa.Integer(), nullable=False),
        sa.Column("unchanged", sa.Integer(), nullable=False),
        sa.Column("values_changed", sa.Integer(), nullable=False),
        sa.Column("refused", sa.Integer(), nullable=False),
        sa.Column("removed", sa.Integer(), nullable=False),
        sa.Column("restored", sa.Integer(), nullable=False),
        sa.Column("kept", sa.Integer(), nullable=False),
        sa.Column("preview", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("undo_of", sa.Uuid(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"], ["connections.id"], name=op.f("fk_loads_connection_id_connections"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_loads_created_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["graph_id"], ["graphs.id"], name=op.f("fk_loads_graph_id_graphs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["model_id"], ["ontology_models.id"], name=op.f("fk_loads_model_id_ontology_models"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["undo_of"], ["loads.id"], name=op.f("fk_loads_undo_of_loads"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["ontology_model_versions.id"],
            name=op.f("fk_loads_version_id_ontology_model_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loads")),
    )
    op.create_index(
        "ix_loads_graph_id_created_at", "loads", ["graph_id", sa.literal_column("created_at DESC")], unique=False
    )
    op.create_index("ix_loads_graph_id_type_key_state", "loads", ["graph_id", "type_key", "state"], unique=False)
    op.create_index(op.f("ix_loads_model_id"), "loads", ["model_id"], unique=False)
    op.create_index(op.f("ix_loads_undo_of"), "loads", ["undo_of"], unique=False)
    op.create_index(
        "uq_loads_one_running_per_type",
        "loads",
        ["graph_id", "type_key"],
        unique=True,
        postgresql_where=sa.text("state = 'running'"),
    )
    op.create_table(
        "load_changes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("load_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.Uuid(), nullable=False),
        sa.Column("record_key", sa.Text(), nullable=False),
        sa.Column("property", sa.Text(), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["load_id"], ["loads.id"], name=op.f("fk_load_changes_load_id_loads"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_load_changes")),
    )
    op.create_index(
        "ix_load_changes_graph_type_record",
        "load_changes",
        ["graph_id", "type_key", "record_key", "property", "id"],
        unique=False,
    )
    op.create_index("ix_load_changes_load_id_id", "load_changes", ["load_id", "id"], unique=False)
    op.create_table(
        "load_records",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("load_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.Uuid(), nullable=False),
        sa.Column("record_key", sa.Text(), nullable=False),
        sa.Column(
            "kind", sa.Enum("created", "updated", "removed", "restored", name="load_record_kind"), nullable=False
        ),
        sa.Column("stamp_before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["load_id"], ["loads.id"], name=op.f("fk_load_records_load_id_loads"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_load_records")),
    )
    op.create_index(
        "ix_load_records_graph_type_record", "load_records", ["graph_id", "type_key", "record_key", "id"], unique=False
    )
    op.create_index(op.f("ix_load_records_load_id"), "load_records", ["load_id"], unique=False)
    op.create_table(
        "load_refusals",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("load_id", sa.Uuid(), nullable=False),
        sa.Column("row", sa.Integer(), nullable=False),
        sa.Column("record_key", sa.Text(), nullable=True),
        sa.Column("property", sa.Text(), nullable=True),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["load_id"], ["loads.id"], name=op.f("fk_load_refusals_load_id_loads"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_load_refusals")),
    )
    op.create_index("ix_load_refusals_load_id_row", "load_refusals", ["load_id", "row"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_load_refusals_load_id_row", table_name="load_refusals")
    op.drop_table("load_refusals")
    op.drop_index(op.f("ix_load_records_load_id"), table_name="load_records")
    op.drop_index("ix_load_records_graph_type_record", table_name="load_records")
    op.drop_table("load_records")
    op.drop_index("ix_load_changes_load_id_id", table_name="load_changes")
    op.drop_index("ix_load_changes_graph_type_record", table_name="load_changes")
    op.drop_table("load_changes")
    op.drop_index("uq_loads_one_running_per_type", table_name="loads", postgresql_where=sa.text("state = 'running'"))
    op.drop_index(op.f("ix_loads_undo_of"), table_name="loads")
    op.drop_index(op.f("ix_loads_model_id"), table_name="loads")
    op.drop_index("ix_loads_graph_id_type_key_state", table_name="loads")
    op.drop_index("ix_loads_graph_id_created_at", table_name="loads")
    op.drop_table("loads")
    for name in ("load_record_kind", "load_state", "load_file_format", "load_how", "load_type_kind"):
        sa.Enum(name=name).drop(op.get_bind(), checkfirst=True)
