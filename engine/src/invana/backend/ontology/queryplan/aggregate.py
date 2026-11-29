"""Run an Aggregate: validate, compile, run, roll up, record.

The database answers a partial row per group; this joins them, cuts dates into week,
month or year buckets, fills a time series' empty buckets, orders and cuts the limit,
so Cypher and Gremlin answer the same rows. Every run is recorded as a plan's is::

    result = await run_aggregate(session, graph, connector, aggregate, principal, caller=caller)
    rows = combine(partials, aggregate, matched)   # the roll-up alone, on the database's partial rows
"""

import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import MatchAggregate, MatchMeasure
from invana.backend.connectors.tools import feature
from invana.backend.core.errors import InvanaError
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.actors import Caller
from invana.backend.ontology.queryplan.compilers import compile_aggregate
from invana.backend.ontology.queryplan.ir import Aggregate
from invana.backend.ontology.queryplan.log import RunStatus, deprecated_in, record_run
from invana.backend.ontology.queryplan.run import RUN_QUERY, Compiled, refuse, stop_after
from invana.backend.ontology.queryplan.validator import Touched, validate_aggregate


class AggregateRow(BaseModel):
    """One group and its measures; ``group`` is null when ungrouped, a bucket's first day as an ISO date."""

    group: Any
    measures: dict[str, float | int | None]


class AggregateResult(BaseModel):
    """What an aggregate found, the query it ran as, and the run it was recorded as."""

    rows: list[AggregateRow]
    groups: int  # how many groups there were before ``limit``
    compiled: Compiled
    took_ms: float
    run_id: str
    deprecated: list[str] = []  # the deprecated types and properties it read


def _day(value: Any) -> date | None:
    """The UTC day of a stored date or datetime, native or ISO 8601 text; ``None`` when it is neither."""
    if isinstance(value, datetime):
        return (value.astimezone(UTC) if value.tzinfo else value).date()
    if isinstance(value, date):
        return value
    text = str(value)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return _day(parsed)


def _cut(day: date, bucket: str) -> date:
    """The first day of the ``bucket`` ``day`` falls in; weeks are ISO, Monday first."""
    if bucket == "week":
        return day - timedelta(days=day.weekday())
    if bucket == "month":
        return day.replace(day=1)
    if bucket == "year":
        return day.replace(month=1, day=1)
    return day


def _after(day: date, bucket: str) -> date:
    if bucket == "day":
        return day + timedelta(days=1)
    if bucket == "week":
        return day + timedelta(days=7)
    if bucket == "month":
        return date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    return date(day.year + 1, 1, 1)


def _fold(m: MatchMeasure, parts: list[dict[str, Any]]) -> float | int | None:
    """Measure ``m`` over the partial rows of one group: the buckets' days, or a lone group."""
    values = [p[m.name] for p in parts if p.get(m.name) is not None]
    if m.fn == "count":
        return sum(values)
    counted = sum(p.get(f"{m.name}#n") or 0 for p in parts)
    if not values or (m.fn in ("sum", "avg") and not counted):
        return None
    if m.fn == "avg":
        return sum(values) / counted
    return {"sum": sum, "min": min, "max": max}[m.fn](values)


def _text(value: Any) -> Any:
    """A group as JSON holds it: dates as ISO text."""
    if isinstance(value, date | datetime):
        return value.isoformat()
    iso = getattr(value, "iso_format", None)
    return iso() if callable(iso) else value


def _ordered(rows: list[tuple[Any, dict[str, Any]]], aggregate: Aggregate, bucketed: bool) -> list[Any]:
    order = aggregate.order
    by = order.by if order else ("group" if bucketed else aggregate.measures[0].name)
    desc = order.desc if order else not bucketed

    def value(row: tuple[Any, dict[str, Any]]) -> Any:
        return row[0] if by == "group" else row[1][by]

    kept = [r for r in rows if value(r) is not None]
    return sorted(kept, key=value, reverse=desc) + [r for r in rows if value(r) is None]


def combine(
    partials: list[dict[str, Any]], aggregate: Aggregate, matched: MatchAggregate
) -> tuple[list[AggregateRow], int]:
    """The rows of ``aggregate`` from the database's partial rows, and how many groups there were before the limit."""
    bucket = aggregate.group_by.bucket if aggregate.group_by else None
    merged: dict[Any, list[dict[str, Any]]] = {}
    for row in partials:
        group = row["group"]
        if bucket is not None:
            day = _day(group)
            if day is None:
                continue
            group = _cut(day, bucket)
        merged.setdefault(group, []).append(row)
    rows = [(g, {m.name: _fold(m, parts) for m in matched.measures}) for g, parts in merged.items()]
    if bucket is not None and rows:
        days = sorted(g for g, _ in rows)
        empty = {m.name: 0 if m.fn in ("count", "sum") else None for m in matched.measures}
        for day in _days(days[0], days[-1], bucket):
            if day not in merged:
                rows.append((day, dict(empty)))
    rows = _ordered(rows, aggregate, bucket is not None)
    return [AggregateRow(group=_text(g), measures=m) for g, m in rows[: aggregate.limit]], len(rows)


def _days(first: date, last: date, bucket: str) -> list[date]:
    found, day = [], first
    while day <= last:
        found.append(day)
        day = _after(day, bucket)
    return found


@feature(RUN_QUERY)
async def run_aggregate(
    session: AsyncSession,
    graph: Graph,
    connector: Guarded,
    aggregate: Aggregate,
    principal: Principal,
    *,
    caller: Caller,
) -> AggregateResult:
    """Run ``aggregate`` in its plan's World with the guardrails applied, and record the run."""
    touched = Touched()
    found, issues = await validate_aggregate(session, graph, aggregate, principal, touched)
    if found is None:
        await refuse(session, graph, connector, aggregate, issues, caller, touched)
    assert found is not None
    resolved = found.resolved
    resolved.match.scope = resolved.scope.scope()
    compiled = compile_aggregate(connector.manifest.protocol, resolved.match, found.aggregate)
    world = resolved.scope.world
    world_id, snapshot = (world.id if world else None), resolved.scope.snapshot
    record: dict[str, Any] = {
        "world_id": world_id,
        "snapshot": snapshot,
        "caller": caller,
        "protocol": compiled.protocol,
        "aggregated": found.aggregated,
        "touched": touched,
    }
    started = time.perf_counter()
    try:
        partials = await stop_after(connector.within(world_id).run_aggregate_compiled(compiled))
    except InvanaError as error:
        took = (time.perf_counter() - started) * 1000
        run = await record_run(
            session, graph, aggregate, status=RunStatus.FAILED, error_code=error.code, took_ms=took, **record
        )
        await session.commit()
        error.extra["run_id"] = str(run.id)
        raise
    took = (time.perf_counter() - started) * 1000
    rows, groups = combine(partials, aggregate, found.aggregate)
    run = await record_run(session, graph, aggregate, status=RunStatus.OK, rows=len(rows), took_ms=took, **record)
    return AggregateResult(
        rows=rows,
        groups=groups,
        compiled=Compiled.of(compiled),
        took_ms=round(took, 2),
        run_id=str(run.id),
        deprecated=await deprecated_in(session, run),
    )
