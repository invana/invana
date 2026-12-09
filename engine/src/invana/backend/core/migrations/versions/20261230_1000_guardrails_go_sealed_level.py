"""Guardrails go, and a policy gains the Sealed level below Hidden.

The Graph's owner sees every value, so nothing limits people: ``ontology_guardrails`` and its rule type are dropped,
the ``guardrail_changed`` access events and the places and recents on the Guardrails page are deleted, and
``place_section`` loses ``guardrails``. ``policy_level`` gains ``sealed``, strictest first.

Revision ID: 8d3f2a6c1e57
Revises: 61b71e37f1ea
Created: 2026-12-30 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8d3f2a6c1e57"
down_revision: str | None = "61b71e37f1ea"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SECTIONS = (
    "explore",
    "board",
    "global_model",
    "database",
    "usage",
    "performance",
    "model",
    "type",
    "records",
    "type_records",
    "record",
    "loads",
    "load",
    "world",
)
PLACES = ("user_places", "user_recents")
LEVELS = (
    ("policy_models", "default_level"),
    ("policy_fields", "level"),
    ("step_fields", "level"),
    ("step_fields_daily", "level"),
)


def _sections(values: tuple[str, ...]) -> None:
    """Make ``place_section`` exactly ``values``, for both tables that use it."""
    op.execute("ALTER TYPE place_section RENAME TO place_section_old")
    op.execute(f"CREATE TYPE place_section AS ENUM ({', '.join(repr(v) for v in values)})")
    for table in PLACES:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN section TYPE place_section USING section::text::place_section")
    op.execute("DROP TYPE place_section_old")


def upgrade() -> None:
    op.execute("ALTER TYPE policy_level ADD VALUE IF NOT EXISTS 'sealed' BEFORE 'hidden'")
    op.execute("DELETE FROM access_events WHERE action = 'guardrail_changed'")
    for table in PLACES:
        op.execute(f"DELETE FROM {table} WHERE section = 'guardrails'")
    _sections(SECTIONS)
    op.drop_index(op.f("ix_ontology_guardrails_graph_id"), table_name="ontology_guardrails")
    op.drop_table("ontology_guardrails")
    sa.Enum(name="ontology_guardrail_rule").drop(op.get_bind())


def downgrade() -> None:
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
    _sections((*SECTIONS[:6], "guardrails", *SECTIONS[6:]))
    for table, column in LEVELS:
        op.execute(f"UPDATE {table} SET {column} = 'hidden' WHERE {column} = 'sealed'")
    op.execute("ALTER TYPE policy_level RENAME TO policy_level_old")
    op.execute("CREATE TYPE policy_level AS ENUM ('hidden', 'metadata_only', 'masked', 'readable')")
    for table, column in LEVELS:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} DROP DEFAULT")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE policy_level USING {column}::text::policy_level")
    op.execute("DROP TYPE policy_level_old")
