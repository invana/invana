"""How connections are used, read from ``usage_daily`` and the access record.

The guard writes every tool call; the recorder rolls each into its day's
``usage_daily`` row. This module only reads those rows back, so the numbers
Studio shows are counted by the engine::

    usage = await usage_summary(session, connection, start=date(2026, 11, 1), end=date(2026, 11, 30))
    usage.calls, usage.p95_ms, usage.by_tool[0]          # Ranked(name="read_schema", calls=412)

    listed = await usage_by_connection(session, start=..., end=...)   # totals, and one row per connection

p50 and p95 are the upper edge of the duration bucket they fall in.
"""

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, column, func, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import User
from invana.backend.access.record.recorder import (
    DURATION_EDGES_MS,
    AccessAction,
    AccessEvent,
    Outcome,
    UsageDaily,
)
from invana.backend.core.db import utcnow

TOP = 10
NO_PERSON = "Unknown"  # a call whose user was deleted, or that had none
NO_WORLD = "No World"  # a call outside any World: a connection diagnostic or a tool called by name

_worlds = table("worlds", column("id"), column("name"))  # ontology owns the table; read here by name only


class Ranked(BaseModel):
    """One line of a breakdown: a name and how many calls (tokens, for LLM providers) it had."""

    name: str
    calls: int


class PerDay(BaseModel):
    """Calls on one UTC day."""

    day: date
    calls: int


class Refusal(BaseModel):
    """A call the guard turned away."""

    at: datetime
    who: str
    tool: str
    why: str


class Usage(BaseModel):
    """One connection's use between ``start`` and ``end``, both UTC days, inclusive."""

    start: date = Field(serialization_alias="from")
    end: date = Field(serialization_alias="to")
    calls: int
    refused: int
    failed: int
    p50_ms: int | None  # null with no timed call
    p95_ms: int | None
    tokens_in: int | None  # LLM providers only
    tokens_out: int | None
    per_day: list[PerDay]  # every day from start to end
    by_tool: list[Ranked]
    by_person: list[Ranked]
    by_world: list[Ranked]
    by_dataset: list[Ranked] | None  # dataset families only
    by_llm: list[Ranked] | None  # LLM providers only
    latest_refused: list[Refusal]


class ConnectionUsage(BaseModel):
    """One connection's use, as the Connections list shows it."""

    connection_id: uuid.UUID
    calls: int
    refused: int
    failed: int
    p95_ms: int | None
    per_day: list[PerDay]
    top_person: str | None
    last_used_at: datetime | None


class UsageList(BaseModel):
    """Every used connection's use, and the totals across them."""

    start: date = Field(serialization_alias="from")
    end: date = Field(serialization_alias="to")
    calls: int
    refused: int
    failed: int
    connections: list[ConnectionUsage]


def window(start: date | None, end: date | None) -> tuple[date, date]:
    """``start`` and ``end`` with their defaults: the last 30 days, today included."""
    end = end or utcnow().date()
    return start or end - timedelta(days=29), end


def percentile(buckets: list[int], share: float) -> int | None:
    """The upper edge of the bucket holding the ``share`` percentile; the last edge past it; null with no call."""
    total = sum(buckets)
    if total == 0:
        return None
    seen = 0
    for i, count in enumerate(buckets):
        seen += count
        if seen >= share * total:
            return DURATION_EDGES_MS[min(i, len(DURATION_EDGES_MS) - 1)]
    return DURATION_EDGES_MS[-1]


def _add(buckets: list[int], more: list[int]) -> list[int]:
    return [a + b for a, b in zip(buckets, more, strict=True)] if buckets else list(more)


def _days(start: date, end: date, counted: dict[date, int]) -> list[PerDay]:
    return [
        PerDay(day=start + timedelta(days=i), calls=counted.get(start + timedelta(days=i), 0))
        for i in range((end - start).days + 1)
    ]


def _ranked(counted: dict[str, int]) -> list[Ranked]:
    """Largest first, at most ``TOP``, then one ``other`` line for the rest."""
    ordered = sorted(counted.items(), key=lambda kv: (-kv[1], kv[0]))
    lines = [Ranked(name=name, calls=calls) for name, calls in ordered[:TOP]]
    rest = sum(calls for _, calls in ordered[TOP:])
    return [*lines, Ranked(name="other", calls=rest)] if rest else lines


async def _by(session: AsyncSession, where: list[ColumnElement[bool]], key: Any, outer: Any = None) -> dict[str, int]:
    query = select(key, func.sum(UsageDaily.calls)).where(*where).group_by(key)
    if outer is not None:
        query = query.select_from(UsageDaily).outerjoin(*outer)
    return {str(name): int(calls) for name, calls in (await session.execute(query)).all()}


async def _tokens_by_llm(session: AsyncSession, where: list[ColumnElement[bool]]) -> dict[str, int]:
    tokens = func.sum(UsageDaily.tokens_in + UsageDaily.tokens_out)
    query = select(UsageDaily.llm, tokens).where(*where, UsageDaily.llm.is_not(None)).group_by(UsageDaily.llm)
    return {str(name): int(total) for name, total in (await session.execute(query)).all()}


async def usage_summary(
    session: AsyncSession,
    user_id: uuid.UUID,
    connection_id: uuid.UUID,
    *,
    start: date,
    end: date,
    datasets: bool = False,
    llm: bool = False,
) -> Usage:
    """The person's own use of ``connection_id``, ``start`` to ``end``; ``datasets`` adds By dataset, ``llm`` tokens."""
    where = [
        UsageDaily.connection_id == connection_id,
        UsageDaily.user_id == user_id,
        UsageDaily.day >= start,
        UsageDaily.day <= end,
    ]
    rows = (await session.scalars(select(UsageDaily).where(*where))).all()
    buckets: list[int] = []
    per_day: dict[date, int] = {}
    for row in rows:
        buckets = _add(buckets, row.duration_buckets)
        per_day[row.day] = per_day.get(row.day, 0) + row.calls
    person = func.coalesce(User.username, NO_PERSON)
    world = func.coalesce(_worlds.c.name, NO_WORLD)
    refusals = await session.execute(
        select(AccessEvent.occurred_at, AccessEvent.username, AccessEvent.tool, AccessEvent.detail)
        .where(
            AccessEvent.connection_id == connection_id,
            AccessEvent.user_id == user_id,
            AccessEvent.action == AccessAction.TOOL_CALLED,
            AccessEvent.outcome == Outcome.DENIED,
            func.date(func.timezone("utc", AccessEvent.occurred_at)).between(start, end),
        )
        .order_by(AccessEvent.id.desc())
        .limit(TOP)
    )
    return Usage(
        start=start,
        end=end,
        calls=sum(r.calls for r in rows),
        refused=sum(r.refused for r in rows),
        failed=sum(r.failed for r in rows),
        p50_ms=percentile(buckets, 0.5),
        p95_ms=percentile(buckets, 0.95),
        tokens_in=sum(r.tokens_in for r in rows) if llm else None,
        tokens_out=sum(r.tokens_out for r in rows) if llm else None,
        per_day=_days(start, end, per_day),
        by_tool=_ranked(await _by(session, where, UsageDaily.tool)),
        by_person=_ranked(await _by(session, where, person, (User, User.id == UsageDaily.user_id))),
        by_world=_ranked(await _by(session, where, world, (_worlds, _worlds.c.id == UsageDaily.world_id))),
        by_dataset=(
            _ranked(await _by(session, [*where, UsageDaily.dataset.is_not(None)], UsageDaily.dataset))
            if datasets
            else None
        ),
        by_llm=_ranked(await _tokens_by_llm(session, where)) if llm else None,
        latest_refused=[
            Refusal(at=at, who=who or NO_PERSON, tool=tool or "", why=str(detail.get("why", "")))
            for at, who, tool, detail in refusals.all()
        ],
    )


async def usage_by_connection(session: AsyncSession, user_id: uuid.UUID, *, start: date, end: date) -> UsageList:
    """The person's own calls on each connection they used: refusals, failures, p95, calls a day, last use, totals."""
    where = [UsageDaily.user_id == user_id, UsageDaily.day >= start, UsageDaily.day <= end]
    rows = (await session.scalars(select(UsageDaily).where(*where))).all()
    person = func.coalesce(User.username, NO_PERSON)
    by_person = await session.execute(
        select(UsageDaily.connection_id, person, func.sum(UsageDaily.calls))
        .select_from(UsageDaily)
        .outerjoin(User, User.id == UsageDaily.user_id)
        .where(*where)
        .group_by(UsageDaily.connection_id, person)
    )
    top: dict[uuid.UUID, tuple[int, str]] = {}
    for connection_id, name, calls in by_person.all():
        if connection_id not in top or (-calls, name) < (-top[connection_id][0], top[connection_id][1]):
            top[connection_id] = (int(calls), name)
    last_used = dict(
        (
            await session.execute(
                select(AccessEvent.connection_id, func.max(AccessEvent.occurred_at))
                .where(
                    AccessEvent.connection_id.is_not(None),
                    AccessEvent.user_id == user_id,
                    AccessEvent.action == AccessAction.TOOL_CALLED,
                )
                .group_by(AccessEvent.connection_id)
            )
        ).all()
    )
    grouped: dict[uuid.UUID, list[UsageDaily]] = {}
    for row in rows:
        grouped.setdefault(row.connection_id, []).append(row)
    out = []
    for connection_id, held in grouped.items():
        buckets: list[int] = []
        per_day: dict[date, int] = {}
        for row in held:
            buckets = _add(buckets, row.duration_buckets)
            per_day[row.day] = per_day.get(row.day, 0) + row.calls
        out.append(
            ConnectionUsage(
                connection_id=connection_id,
                calls=sum(r.calls for r in held),
                refused=sum(r.refused for r in held),
                failed=sum(r.failed for r in held),
                p95_ms=percentile(buckets, 0.95),
                per_day=_days(start, end, per_day),
                top_person=top[connection_id][1] if connection_id in top else None,
                last_used_at=last_used.get(connection_id),
            )
        )
    return UsageList(
        start=start,
        end=end,
        calls=sum(r.calls for r in rows),
        refused=sum(r.refused for r in rows),
        failed=sum(r.failed for r in rows),
        connections=out,
    )
