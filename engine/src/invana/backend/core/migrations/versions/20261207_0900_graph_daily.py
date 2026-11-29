"""A Graph's days: ``graph_daily``, one row per Graph and per model per UTC day, kept for ever.

The upgrade fills it from what the engine already kept: the query runs still inside the retention, every settled
load (an undo is not one) and every governance event of a Graph that still exists, each on the Graph's row and its
model's. Past drift and conformance counts were never kept, so those days stay null.

Revision ID: a31505284a5b
Revises: 3e8b1f6a9c27
Created: 2026-12-07 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a31505284a5b"
down_revision: str | None = "3e8b1f6a9c27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EDGES = "ARRAY[5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000, 60000]"  # DURATION_EDGES_MS
BUCKETS = ", ".join(f"coalesce(sum((bucket = {i})::int), 0)" for i in range(14))
DAY = "(({at}) AT TIME ZONE 'utc')::date"

FACTS = f"""
    SELECT q.graph_id, m.id AS model_id, {DAY.format(at="q.created_at")} AS day, 1 AS queries,
           (q.status::text = 'refused')::int AS refused, (q.status::text = 'failed')::int AS failed,
           (SELECT count(*) FROM unnest({EDGES}) e WHERE q.took_ms > e)::int AS bucket,
           0 AS loads, 0 AS records_written, 0 AS rows_refused, 0 AS events
    FROM query_runs q
    CROSS JOIN LATERAL (
        SELECT NULL::uuid AS id
        UNION ALL SELECT o.id FROM ontology_models o WHERE o.id = ANY(q.model_ids)
    ) m
    UNION ALL
    SELECT l.graph_id, m.id, {DAY.format(at="l.finished_at")}, 0, 0, 0, NULL,
           1, l.created + l.updated, l.refused, 0
    FROM loads l
    CROSS JOIN LATERAL (SELECT NULL::uuid AS id UNION ALL SELECT l.model_id) m
    WHERE l.finished_at IS NOT NULL AND l.how::text <> 'undo'
    UNION ALL
    SELECT a.graph_id, m.id, {DAY.format(at="a.occurred_at")}, 0, 0, 0, NULL, 0, 0, 0, 1
    FROM access_events a
    CROSS JOIN LATERAL (
        SELECT NULL::uuid AS id
        UNION ALL
        SELECT named.id FROM (
            SELECT coalesce(
                (SELECT o.id FROM ontology_models o WHERE o.graph_id = a.graph_id AND o.name = a.detail ->> 'model'),
                (SELECT l.model_id FROM loads l WHERE l.id::text = a.detail ->> 'load')
            ) AS id
        ) named
        WHERE named.id IS NOT NULL AND a.action::text <> 'model_deleted'
    ) m
    WHERE a.graph_id IN (SELECT id FROM graphs)
"""


def upgrade() -> None:
    op.create_table(
        "graph_daily",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("graph_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("queries", sa.Integer(), server_default="0", nullable=False),
        sa.Column("refused", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duration_buckets", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("loads", sa.Integer(), server_default="0", nullable=False),
        sa.Column("records_written", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rows_refused", sa.Integer(), server_default="0", nullable=False),
        sa.Column("events", sa.Integer(), server_default="0", nullable=False),
        sa.Column("drift", sa.Integer(), nullable=True),
        sa.Column("breaking", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["graph_id"], ["graphs.id"], name=op.f("fk_graph_daily_graph_id_graphs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["ontology_models.id"],
            name=op.f("fk_graph_daily_model_id_ontology_models"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_graph_daily")),
        sa.UniqueConstraint(
            "graph_id", "model_id", "day", name="uq_graph_daily_key", postgresql_nulls_not_distinct=True
        ),
    )
    op.execute(f"""
        INSERT INTO graph_daily
            (graph_id, model_id, day, queries, refused, failed, duration_buckets,
             loads, records_written, rows_refused, events)
        SELECT graph_id, model_id, day, sum(queries), sum(refused), sum(failed), ARRAY[{BUCKETS}],
               sum(loads), sum(records_written), sum(rows_refused), sum(events)
        FROM ({FACTS}) facts
        GROUP BY graph_id, model_id, day
    """)


def downgrade() -> None:
    op.drop_table("graph_daily")
