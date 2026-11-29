"""A Graph's days, read from ``graph_daily``: the numbers behind the activity grids and the Health trends.

Each fact adds to its day's row as it settles (``add_day`` and ``set_checked`` in the recorder): a query run, a load, a
governance event, a drift check. This module only reads the rows back, one entry per day, oldest first, a day with
nothing answered as zeros, so Studio draws a grid without counting::

    activity = await graph_activity(session, graph, model=None, days=371)
    activity.days[-1].queries, activity.days[-1].p95_ms     # today: 12, 250
    activity.totals.queries, activity.totals.refused_days   # the window: 112940, 3

p95 is the upper edge of the duration bucket it falls in.
"""

from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.record.recorder import DURATION_EDGES_MS, GraphDaily
from invana.backend.connectors.usage import percentile
from invana.backend.core.db import utcnow
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Model


class ActivityDay(BaseModel):
    """One UTC day of a Graph, or of one model."""

    day: date
    queries: int = 0
    refused: int = 0
    failed: int = 0
    duration_buckets: list[int]
    p95_ms: int | None = None
    loads: int = 0
    records_written: int = 0
    rows_refused: int = 0
    events: int = 0
    drift: int | None = None
    breaking: int | None = None


class ActivityTotals(BaseModel):
    """The window's sums, and how many of its days refused something."""

    queries: int
    refused: int
    failed: int
    p95_ms: int | None
    loads: int
    records_written: int
    rows_refused: int
    events: int
    refused_days: int  # days with a refused query
    rows_refused_days: int  # days a load refused rows


class Activity(BaseModel):
    """Every day of the window, oldest first, and its totals."""

    days: list[ActivityDay]
    totals: ActivityTotals


async def graph_activity(session: AsyncSession, graph: Graph, *, model: Model | None, days: int) -> Activity:
    """The last ``days`` days, today included, of ``graph``, or of ``model`` alone."""
    end = utcnow().date()
    start = end - timedelta(days=days - 1)
    rows = await session.scalars(
        select(GraphDaily).where(
            GraphDaily.graph_id == graph.id,
            GraphDaily.model_id == model.id if model else GraphDaily.model_id.is_(None),
            GraphDaily.day >= start,
        )
    )
    by_day = {r.day: r for r in rows}
    empty = [0] * (len(DURATION_EDGES_MS) + 1)
    out = []
    for i in range(days):
        day = start + timedelta(days=i)
        row = by_day.get(day)
        if row is None:
            out.append(ActivityDay(day=day, duration_buckets=empty))
            continue
        out.append(
            ActivityDay(
                day=day,
                queries=row.queries,
                refused=row.refused,
                failed=row.failed,
                duration_buckets=row.duration_buckets,
                p95_ms=percentile(row.duration_buckets, 0.95),
                loads=row.loads,
                records_written=row.records_written,
                rows_refused=row.rows_refused,
                events=row.events,
                drift=row.drift,
                breaking=row.breaking,
            )
        )
    buckets = [sum(b) for b in zip(*(d.duration_buckets for d in out), strict=True)]
    return Activity(
        days=out,
        totals=ActivityTotals(
            queries=sum(d.queries for d in out),
            refused=sum(d.refused for d in out),
            failed=sum(d.failed for d in out),
            p95_ms=percentile(buckets, 0.95),
            loads=sum(d.loads for d in out),
            records_written=sum(d.records_written for d in out),
            rows_refused=sum(d.rows_refused for d in out),
            events=sum(d.events for d in out),
            refused_days=sum(1 for d in out if d.refused),
            rows_refused_days=sum(1 for d in out if d.rows_refused),
        ),
    )
