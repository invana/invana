"""Access policies, agents and the step log.

The policy tables (``access_policies`` and its models, fields, records, paths, tools and attachments), the install's
``private_networks``, ``agents`` with ``assistant_sessions.agent_id``, and the step log: ``run_steps``, ``step_fields``
(partitioned by day, with a default partition until the daily sweep makes each day's), ``step_fields_daily``,
``step_texts``, ``stand_ins`` and ``install_keys``. The built-in policy **Metadata only** is made here; each person's
Assistant agent is made on first read and gets it as its job; each LLM provider is capped by it.

Revision ID: 7759f0af2945
Revises: 9b4e2c7a1f30
Created: 2026-12-10 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7759f0af2945"
down_revision: str | None = "9b4e2c7a1f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "access_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_policies")),
        sa.UniqueConstraint("name", name=op.f("uq_access_policies_name")),
    )
    op.create_table(
        "install_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("public_key", sa.Text(), nullable=False),
        sa.Column("private_key", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_install_keys")),
    )
    op.create_table(
        "private_networks",
        sa.Column("cidr", postgresql.CIDR(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("cidr", name=op.f("pk_private_networks")),
    )
    op.create_table(
        "step_fields_daily",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=True),
        sa.Column("agent_id", sa.Uuid(), nullable=True),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("private", sa.Boolean(), nullable=True),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column(
            "level", sa.Enum("hidden", "metadata_only", "masked", "readable", name="policy_level"), nullable=False
        ),
        sa.Column("steps", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_step_fields_daily")),
        sa.UniqueConstraint(
            "day",
            "graph_id",
            "agent_id",
            "connection_id",
            "private",
            "target",
            "level",
            name="uq_step_fields_daily_key",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(op.f("ix_step_fields_daily_day"), "step_fields_daily", ["day"], unique=False)
    op.create_table(
        "agents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("llm", sa.Text(), nullable=True),
        sa.Column("fallback_connection_id", sa.Uuid(), nullable=True),
        sa.Column("fallback_llm", sa.Text(), nullable=True),
        sa.Column("max_steps", sa.Integer(), nullable=True),
        sa.Column("max_tokens", sa.Integer(), nullable=True),
        sa.Column("max_run_tokens", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"], ["connections.id"], name=op.f("fk_agents_connection_id_connections"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["fallback_connection_id"],
            ["connections.id"],
            name=op.f("fk_agents_fallback_connection_id_connections"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_agents_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agents")),
        sa.UniqueConstraint("user_id", "name", name=op.f("uq_agents_user_id_name")),
    )
    op.create_index(
        "uq_agents_user_id_builtin", "agents", ["user_id"], unique=True, postgresql_where=sa.text("builtin")
    )
    op.create_table(
        "policy_paths",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("access", sa.Enum("none", "read", "read_write", name="policy_file_access"), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name=op.f("fk_policy_paths_connection_id_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["access_policies.id"],
            name=op.f("fk_policy_paths_policy_id_access_policies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_paths")),
        sa.UniqueConstraint(
            "policy_id", "connection_id", "path", name=op.f("uq_policy_paths_policy_id_connection_id_path")
        ),
    )
    op.create_index(op.f("ix_policy_paths_connection_id"), "policy_paths", ["connection_id"], unique=False)
    op.create_table(
        "policy_tools",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("tool", sa.Text(), nullable=False),
        sa.Column("on", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name=op.f("fk_policy_tools_connection_id_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["access_policies.id"],
            name=op.f("fk_policy_tools_policy_id_access_policies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_tools")),
        sa.UniqueConstraint(
            "policy_id", "connection_id", "tool", name=op.f("uq_policy_tools_policy_id_connection_id_tool")
        ),
    )
    op.create_index(op.f("ix_policy_tools_connection_id"), "policy_tools", ["connection_id"], unique=False)
    op.create_table(
        "policy_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=True),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("as", sa.Enum("job", "cap", name="policy_attached_as"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "(\"as\" = 'job' AND agent_id IS NOT NULL AND connection_id IS NULL)"
            " OR (\"as\" = 'cap' AND connection_id IS NOT NULL AND agent_id IS NULL)",
            name=op.f("ck_policy_attachments_one_side"),
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_policy_attachments_agent_id_agents"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name=op.f("fk_policy_attachments_connection_id_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["access_policies.id"],
            name=op.f("fk_policy_attachments_policy_id_access_policies"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_attachments")),
        sa.UniqueConstraint("agent_id", name=op.f("uq_policy_attachments_agent_id")),
        sa.UniqueConstraint("connection_id", name=op.f("uq_policy_attachments_connection_id")),
    )
    op.create_index(op.f("ix_policy_attachments_policy_id"), "policy_attachments", ["policy_id"], unique=False)
    op.create_table(
        "policy_fields",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column(
            "level", sa.Enum("hidden", "metadata_only", "masked", "readable", name="policy_level"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_policy_fields_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["access_policies.id"],
            name=op.f("fk_policy_fields_policy_id_access_policies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_fields")),
        sa.UniqueConstraint("policy_id", "graph_id", "target", name=op.f("uq_policy_fields_policy_id_graph_id_target")),
    )
    op.create_index(op.f("ix_policy_fields_graph_id"), "policy_fields", ["graph_id"], unique=False)
    op.create_table(
        "policy_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("filter", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_policy_records_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["access_policies.id"],
            name=op.f("fk_policy_records_policy_id_access_policies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_records")),
        sa.UniqueConstraint("policy_id", "graph_id", "type", name=op.f("uq_policy_records_policy_id_graph_id_type")),
    )
    op.create_index(op.f("ix_policy_records_graph_id"), "policy_records", ["graph_id"], unique=False)
    op.create_table(
        "policy_models",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column(
            "default_level",
            sa.Enum("hidden", "metadata_only", "masked", "readable", name="policy_level"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_policy_models_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_policy_models_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["access_policies.id"],
            name=op.f("fk_policy_models_policy_id_access_policies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_models")),
        sa.UniqueConstraint("policy_id", "model_id", name=op.f("uq_policy_models_policy_id_model_id")),
    )
    op.create_index(op.f("ix_policy_models_graph_id"), "policy_models", ["graph_id"], unique=False)
    op.create_table(
        "stand_ins",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column("value", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["assistant_sessions.id"],
            name=op.f("fk_stand_ins_session_id_assistant_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("session_id", "token", name=op.f("pk_stand_ins")),
        sa.UniqueConstraint("session_id", "digest", name=op.f("uq_stand_ins_session_id_digest")),
    )
    op.create_table(
        "run_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("turn_n", sa.Integer(), nullable=True),
        sa.Column("board_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("agent_id", sa.Uuid(), nullable=True),
        sa.Column("graph_id", sa.Uuid(), nullable=True),
        sa.Column(
            "kind", sa.Enum("llm", "tool", "query", "file_read", "file_write", name="run_step_kind"), nullable=False
        ),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("job_policy_id", sa.Uuid(), nullable=True),
        sa.Column("cap_policy_id", sa.Uuid(), nullable=True),
        sa.Column("private", sa.Boolean(), nullable=True),
        sa.Column("state", sa.Enum("open", "sent", "refused", "failed", name="run_step_state"), nullable=False),
        sa.Column("refusal", sa.Text(), nullable=True),
        sa.Column("refusal_detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("took_ms", sa.Double(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_run_steps_agent_id_agents"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["board_id"], ["boards.id"], name=op.f("fk_run_steps_board_id_boards"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["cap_policy_id"],
            ["access_policies.id"],
            name=op.f("fk_run_steps_cap_policy_id_access_policies"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name=op.f("fk_run_steps_connection_id_connections"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_run_steps_graph_id_graphs"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["job_policy_id"],
            ["access_policies.id"],
            name=op.f("fk_run_steps_job_policy_id_access_policies"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["assistant_sessions.id"],
            name=op.f("fk_run_steps_session_id_assistant_sessions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_run_steps_user_id_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_steps")),
    )
    op.create_index(op.f("ix_run_steps_agent_id"), "run_steps", ["agent_id"], unique=False)
    op.create_index("ix_run_steps_created_at", "run_steps", ["created_at"], unique=False)
    op.create_index(op.f("ix_run_steps_session_id"), "run_steps", ["session_id"], unique=False)
    op.create_index(op.f("ix_run_steps_user_id"), "run_steps", ["user_id"], unique=False)
    op.create_table(
        "step_fields",
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=True),
        sa.Column(
            "level", sa.Enum("hidden", "metadata_only", "masked", "readable", name="policy_level"), nullable=False
        ),
        sa.Column("stand_ins", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["step_id"], ["run_steps.id"], name=op.f("fk_step_fields_step_id_run_steps"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("step_id", "day", "target", name=op.f("pk_step_fields")),
        postgresql_partition_by="RANGE (day)",
    )
    op.create_table(
        "step_texts",
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("text", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["assistant_sessions.id"],
            name=op.f("fk_step_texts_session_id_assistant_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["step_id"], ["run_steps.id"], name=op.f("fk_step_texts_step_id_run_steps"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("step_id", name=op.f("pk_step_texts")),
    )
    op.create_index(op.f("ix_step_texts_session_id"), "step_texts", ["session_id"])
    op.add_column("assistant_sessions", sa.Column("agent_id", sa.Uuid(), nullable=True))
    op.add_column("assistant_sessions", sa.Column("run_it", sa.Boolean(), server_default="false", nullable=False))
    op.create_index(op.f("ix_assistant_sessions_agent_id"), "assistant_sessions", ["agent_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_assistant_sessions_agent_id_agents"),
        "assistant_sessions",
        "agents",
        ["agent_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute("CREATE TABLE step_fields_default PARTITION OF step_fields DEFAULT")
    op.execute(
        "INSERT INTO access_policies (id, name, note, builtin, version) VALUES "
        "(gen_random_uuid(), 'Metadata only', 'Every model at Metadata only: names and kinds, never a value.', true, 1)"
    )
    op.execute(  # each LLM provider already added is capped by it, so the assistant keeps answering
        'INSERT INTO policy_attachments (id, policy_id, connection_id, "as") '
        "SELECT gen_random_uuid(), p.id, c.id, 'cap' FROM connections c, access_policies p "
        "WHERE p.builtin AND c.kind IN ('openai-compatible', 'ollama', 'lmstudio', 'anthropic', 'claude-agent-sdk')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_assistant_sessions_agent_id_agents"), "assistant_sessions", type_="foreignkey")
    op.drop_index(op.f("ix_assistant_sessions_agent_id"), table_name="assistant_sessions")
    op.drop_column("assistant_sessions", "run_it")
    op.drop_column("assistant_sessions", "agent_id")
    op.drop_index(op.f("ix_step_texts_session_id"), table_name="step_texts")
    op.drop_table("step_texts")
    op.drop_table("step_fields_default")
    op.drop_table("step_fields")
    op.drop_index(op.f("ix_run_steps_user_id"), table_name="run_steps")
    op.drop_index(op.f("ix_run_steps_session_id"), table_name="run_steps")
    op.drop_index("ix_run_steps_created_at", table_name="run_steps")
    op.drop_index(op.f("ix_run_steps_agent_id"), table_name="run_steps")
    op.drop_table("run_steps")
    op.drop_table("stand_ins")
    op.drop_index(op.f("ix_policy_models_graph_id"), table_name="policy_models")
    op.drop_table("policy_models")
    op.drop_index(op.f("ix_policy_records_graph_id"), table_name="policy_records")
    op.drop_table("policy_records")
    op.drop_index(op.f("ix_policy_fields_graph_id"), table_name="policy_fields")
    op.drop_table("policy_fields")
    op.drop_index(op.f("ix_policy_attachments_policy_id"), table_name="policy_attachments")
    op.drop_table("policy_attachments")
    op.drop_index(op.f("ix_policy_tools_connection_id"), table_name="policy_tools")
    op.drop_table("policy_tools")
    op.drop_index(op.f("ix_policy_paths_connection_id"), table_name="policy_paths")
    op.drop_table("policy_paths")
    op.drop_index("uq_agents_user_id_builtin", table_name="agents", postgresql_where=sa.text("builtin"))
    op.drop_table("agents")
    op.drop_index(op.f("ix_step_fields_daily_day"), table_name="step_fields_daily")
    op.drop_table("step_fields_daily")
    op.drop_table("private_networks")
    op.drop_table("install_keys")
    op.drop_table("access_policies")
    for name in ("policy_level", "policy_file_access", "policy_attached_as", "run_step_kind", "run_step_state"):
        sa.Enum(name=name).drop(op.get_bind())
