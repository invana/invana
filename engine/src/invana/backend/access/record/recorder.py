"""``access_events``, ``usage_daily`` and the recorder that writes them.

Each event is written in its own transaction, so a request that fails still
leaves its event, and a write that fails never fails the request (it is logged
as ``access_record_failed`` instead)::

    await recorder.record(AccessAction.SIGN_IN, context, status=200, user_id=user.id, username=user.username)

A governance event (a model published, a draft discarded, a load settled …) is written with its change, in the
change's own transaction, and names its Graph; no event, no change. It is never pruned::

    await recorder.record_in(session, AccessAction.MODEL_PUBLISHED, context, graph_id=g.id, user_id=..., detail={...})

Every governance event also adds one to its day's ``graph_daily`` row, the Graph's and its model's: a Graph's days,
kept for ever, which query runs and loads add to through ``add_day``, and drift and conformance checks set through
``set_checked``.

A ``tool_called`` event carries the connection, tool, World, duration and
outcome of the call, and adds to its day's ``usage_daily`` row in the same
transaction, so a connection's use is read from a few rows instead of every
event. Durations are counted in fixed buckets (``DURATION_EDGES_MS``)::

    await recorder.record(AccessAction.TOOL_CALLED, context, status=200, connection_id=c.id,
                          tool="read_schema", duration_ms=42, ok=True)
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from sqlalchemy import (
    BigInteger,
    Enum,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
    and_,
    delete,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal, User
from invana.backend.core.db import Base, Database, HasId
from invana.backend.core.logging import get_logger

log = get_logger(__name__)


ERROR_CHARS = 500


class AccessAction(StrEnum):
    """What happened."""

    SIGN_IN = "sign_in"
    SIGN_IN_FAILED = "sign_in_failed"
    SIGN_OUT = "sign_out"
    REFRESH_REUSED = "refresh_reused"
    API_KEY_CREATED = "api_key_created"
    API_KEY_REVOKED = "api_key_revoked"
    API_KEY_CHANGED = "api_key_changed"  # the agent it acts as
    USER_CHANGED = "user_changed"
    PASSWORD_CHANGED = "password_changed"
    ACCESS_DENIED = "access_denied"
    CONNECTION_CREATED = "connection_created"
    CONNECTION_UPDATED = "connection_updated"
    CONNECTION_DELETED = "connection_deleted"
    TOOL_CALLED = "tool_called"
    MODEL_REPAIRED = "model_repaired"
    INDEX_DROPPED = "index_dropped"
    WORLD_CHANGED = "world_changed"
    LLM_DEFAULTS_CHANGED = "llm_defaults_changed"
    BOARD_READ = "board_read"
    STORAGE_CHANGED = "storage_changed"
    PROPOSAL_ACCEPTED = "proposal_accepted"
    PROPOSAL_REJECTED = "proposal_rejected"
    MODEL_CREATED = "model_created"
    MODEL_DELETED = "model_deleted"
    MODEL_HUE_CHANGED = "model_hue_changed"
    DRAFT_STARTED = "draft_started"
    DRAFT_DISCARDED = "draft_discarded"
    MODEL_PUBLISHED = "model_published"
    STITCH_DECLARED = "stitch_declared"
    STITCH_CHANGED = "stitch_changed"
    STITCH_REMOVED = "stitch_removed"
    TYPE_ICON_CHANGED = "type_icon_changed"
    LOAD_SETTLED = "load_settled"
    LOAD_UNDONE = "load_undone"
    GRAPH_DELETED = "graph_deleted"
    POLICY_CHANGED = "policy_changed"


class Outcome(StrEnum):
    """Whether the action was allowed."""

    ALLOWED = "allowed"
    DENIED = "denied"


DENIED_ACTIONS = frozenset({AccessAction.SIGN_IN_FAILED, AccessAction.REFRESH_REUSED, AccessAction.ACCESS_DENIED})

GOVERNANCE_ACTIONS = frozenset(
    {
        AccessAction.MODEL_CREATED,
        AccessAction.MODEL_DELETED,
        AccessAction.MODEL_HUE_CHANGED,
        AccessAction.DRAFT_STARTED,
        AccessAction.DRAFT_DISCARDED,
        AccessAction.MODEL_PUBLISHED,
        AccessAction.MODEL_REPAIRED,
        AccessAction.INDEX_DROPPED,
        AccessAction.STITCH_DECLARED,
        AccessAction.STITCH_CHANGED,
        AccessAction.STITCH_REMOVED,
        AccessAction.TYPE_ICON_CHANGED,
        AccessAction.LOAD_SETTLED,
        AccessAction.LOAD_UNDONE,
        AccessAction.WORLD_CHANGED,
        AccessAction.PROPOSAL_ACCEPTED,
        AccessAction.PROPOSAL_REJECTED,
        AccessAction.GRAPH_DELETED,
    }
)
"""A Graph's history: written with the change, kept for ever, read by Graph on History."""

DURATION_EDGES_MS = (5, 10, 25, 50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 30_000, 60_000)
"""Upper edges of the duration buckets; one more bucket holds every call past the last."""


def duration_bucket(duration_ms: float) -> int:
    """The index of the bucket ``duration_ms`` falls in."""
    return next((i for i, edge in enumerate(DURATION_EDGES_MS) if duration_ms <= edge), len(DURATION_EDGES_MS))


class AccessEvent(HasId, Base):
    """One security event; ids are UUIDv7, so newest first is ``id`` descending."""

    __tablename__ = "access_events"
    __table_args__ = (
        Index("ix_access_events_connection_id_occurred_at", "connection_id", "occurred_at"),
        Index("ix_access_events_action_occurred_at", "action", "occurred_at"),
        Index("ix_access_events_connection_id_ok_occurred_at", "connection_id", "ok", "occurred_at"),
        Index("ix_access_events_occurred_at", "occurred_at"),
        Index("ix_access_events_graph_id_id", "graph_id", "id"),
    )

    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now())  # set by the database
    action: Mapped[AccessAction] = mapped_column(
        Enum(AccessAction, native_enum=False, length=40, values_callable=lambda e: [m.value for m in e]),
        index=True,
    )
    outcome: Mapped[Outcome] = mapped_column(
        Enum(Outcome, name="access_outcome", values_callable=lambda e: [m.value for m in e])
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    username: Mapped[str | None]  # the user's, or what a failed sign-in typed
    via: Mapped[str | None]  # password · refresh_token · access_token · api_key
    method: Mapped[str]
    path: Mapped[str]
    status: Mapped[int]
    ip: Mapped[str | None]
    user_agent: Mapped[str | None]
    request_id: Mapped[str]
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("connections.id", ondelete="SET NULL"))
    tool: Mapped[str | None]  # the tool called
    dataset: Mapped[str | None]  # the dataset a dataset tool read
    llm: Mapped[str | None]  # the LLM an LLM provider's generate called
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"))
    graph_id: Mapped[uuid.UUID | None]  # a governance event's Graph; no foreign key, so it outlives the Graph
    duration_ms: Mapped[int | None]  # null for a refusal
    ok: Mapped[bool | None]  # false for a source error or an is_error result; null for a refusal
    tokens_in: Mapped[int | None]  # LLM provider calls only
    tokens_out: Mapped[int | None]
    error: Mapped[str | None]  # a failed or refused call's error or reason, cut to 500 characters
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assistant_sessions.id", ondelete="SET NULL")
    )  # the conversation a call was made through
    turn_n: Mapped[int | None]  # its turn
    step_n: Mapped[int | None]  # its tool step, from 1; null for an LLM's own step


class UsageDaily(Base):
    """Tool calls rolled up by UTC day, connection, tool, person and World."""

    __tablename__ = "usage_daily"
    __table_args__ = (
        UniqueConstraint(
            "day",
            "connection_id",
            "tool",
            "dataset",
            "llm",
            "user_id",
            "world_id",
            name="uq_usage_daily_key",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    day: Mapped[date]  # UTC
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"))
    tool: Mapped[str]
    dataset: Mapped[str | None]  # the dataset a dataset tool read
    llm: Mapped[str | None]  # the LLM a generate called
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"))
    calls: Mapped[int] = mapped_column(default=0)  # every call; refused and failed are among them
    refused: Mapped[int] = mapped_column(default=0)
    failed: Mapped[int] = mapped_column(default=0)
    duration_buckets: Mapped[list[int]] = mapped_column(ARRAY(Integer))  # calls per DURATION_EDGES_MS bucket
    tokens_in: Mapped[int] = mapped_column(BigInteger, default=0)
    tokens_out: Mapped[int] = mapped_column(BigInteger, default=0)


_ADD_USAGE = text(
    """
    INSERT INTO usage_daily
        (day, connection_id, tool, dataset, llm, user_id, world_id,
         calls, refused, failed, duration_buckets, tokens_in, tokens_out)
    VALUES ((now() AT TIME ZONE 'utc')::date, :connection_id, :tool, :dataset, :llm, :user_id, :world_id,
            1, :refused, :failed, :buckets, :tokens_in, :tokens_out)
    ON CONFLICT ON CONSTRAINT uq_usage_daily_key DO UPDATE SET
        calls = usage_daily.calls + 1,
        refused = usage_daily.refused + EXCLUDED.refused,
        failed = usage_daily.failed + EXCLUDED.failed,
        duration_buckets = (
            SELECT array_agg(a + b ORDER BY i)
            FROM unnest(usage_daily.duration_buckets, EXCLUDED.duration_buckets) WITH ORDINALITY AS t(a, b, i)
        ),
        tokens_in = usage_daily.tokens_in + EXCLUDED.tokens_in,
        tokens_out = usage_daily.tokens_out + EXCLUDED.tokens_out
    """
)


class GraphDaily(Base):
    """A Graph's day, or one model's: query runs, loads, governance events and the last checks, by UTC day."""

    __tablename__ = "graph_daily"
    __table_args__ = (
        UniqueConstraint("graph_id", "model_id", "day", name="uq_graph_daily_key", postgresql_nulls_not_distinct=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"))
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ontology_models.id", ondelete="CASCADE")
    )  # null: the whole Graph
    day: Mapped[date]  # UTC
    queries: Mapped[int] = mapped_column(server_default="0")  # every run; refused and failed are among them
    refused: Mapped[int] = mapped_column(server_default="0")
    failed: Mapped[int] = mapped_column(server_default="0")
    duration_buckets: Mapped[list[int]] = mapped_column(ARRAY(Integer))  # runs per DURATION_EDGES_MS bucket
    loads: Mapped[int] = mapped_column(server_default="0")  # loads that settled; an undo is not one
    records_written: Mapped[int] = mapped_column(server_default="0")  # created + updated
    rows_refused: Mapped[int] = mapped_column(server_default="0")
    events: Mapped[int] = mapped_column(server_default="0")  # governance events
    drift: Mapped[int | None]  # the day's last drift count; null with no check
    breaking: Mapped[int | None]  # the day's last conformance count; null with no check


_ADD_DAY = text(
    """
    INSERT INTO graph_daily
        (graph_id, model_id, day, queries, refused, failed, duration_buckets,
         loads, records_written, rows_refused, events)
    SELECT :graph_id, m, (now() AT TIME ZONE 'utc')::date, :queries, :refused, :failed, :buckets,
           :loads, :records_written, :rows_refused, :events
    FROM unnest(CAST(:model_ids AS uuid[])) WITH ORDINALITY AS t(m, i) ORDER BY i
    ON CONFLICT ON CONSTRAINT uq_graph_daily_key DO UPDATE SET
        queries = graph_daily.queries + EXCLUDED.queries,
        refused = graph_daily.refused + EXCLUDED.refused,
        failed = graph_daily.failed + EXCLUDED.failed,
        duration_buckets = (
            SELECT array_agg(a + b ORDER BY i)
            FROM unnest(graph_daily.duration_buckets, EXCLUDED.duration_buckets) WITH ORDINALITY AS t(a, b, i)
        ),
        loads = graph_daily.loads + EXCLUDED.loads,
        records_written = graph_daily.records_written + EXCLUDED.records_written,
        rows_refused = graph_daily.rows_refused + EXCLUDED.rows_refused,
        events = graph_daily.events + EXCLUDED.events
    """
)

_SET_CHECKED = {
    column: text(
        f"""
        INSERT INTO graph_daily (graph_id, model_id, day, duration_buckets, {column})
        SELECT :graph_id, m, (now() AT TIME ZONE 'utc')::date, :buckets, n
        FROM unnest(CAST(:model_ids AS uuid[]), CAST(:counts AS integer[])) WITH ORDINALITY AS t(m, n, i) ORDER BY i
        ON CONFLICT ON CONSTRAINT uq_graph_daily_key DO UPDATE SET {column} = EXCLUDED.{column}
        """
    )
    for column in ("drift", "breaking")
}


def _rows(model_ids: Sequence[uuid.UUID | None]) -> list[uuid.UUID | None]:
    """The Graph's row first, then each model's once, in one order, so two writers lock rows alike."""
    return [None, *sorted({m for m in model_ids if m is not None})]


async def add_day(
    session: AsyncSession,
    graph_id: uuid.UUID,
    model_ids: Sequence[uuid.UUID | None] = (),
    *,
    queries: int = 0,
    refused: int = 0,
    failed: int = 0,
    duration_ms: float | None = None,
    loads: int = 0,
    records_written: int = 0,
    rows_refused: int = 0,
    events: int = 0,
) -> None:
    """Add to today's ``graph_daily`` row of the Graph and of each model, in ``session``: the fact's transaction.

    ``duration_ms`` is one run's time, counted in its bucket.
    """
    buckets = [0] * (len(DURATION_EDGES_MS) + 1)
    if duration_ms is not None:
        buckets[duration_bucket(duration_ms)] = 1
    await session.flush()  # a model made in this session exists before its row names it
    await session.execute(
        _ADD_DAY,
        {
            "graph_id": graph_id,
            "model_ids": _rows(model_ids),
            "queries": queries,
            "refused": refused,
            "failed": failed,
            "buckets": buckets,
            "loads": loads,
            "records_written": records_written,
            "rows_refused": rows_refused,
            "events": events,
        },
    )


async def set_checked(
    session: AsyncSession,
    graph_id: uuid.UUID,
    column: Literal["drift", "breaking"],
    total: int,
    by_model: dict[uuid.UUID, int],
) -> None:
    """Set today's drift or breaking nodes: ``total`` on the Graph's row, each model's own count on its row."""
    ids = _rows(list(by_model))
    await session.execute(
        _SET_CHECKED[column],
        {
            "graph_id": graph_id,
            "model_ids": ids,
            "counts": [total if m is None else by_model[m] for m in ids],
            "buckets": [0] * (len(DURATION_EDGES_MS) + 1),
        },
    )


_FOLD_WORLD = text(
    """
    INSERT INTO usage_daily
        (day, connection_id, tool, dataset, llm, user_id, world_id,
         calls, refused, failed, duration_buckets, tokens_in, tokens_out)
    SELECT day, connection_id, tool, dataset, llm, user_id, NULL,
           calls, refused, failed, duration_buckets, tokens_in, tokens_out
    FROM usage_daily WHERE world_id = :world_id
    ON CONFLICT ON CONSTRAINT uq_usage_daily_key DO UPDATE SET
        calls = usage_daily.calls + EXCLUDED.calls,
        refused = usage_daily.refused + EXCLUDED.refused,
        failed = usage_daily.failed + EXCLUDED.failed,
        duration_buckets = (
            SELECT array_agg(a + b ORDER BY i)
            FROM unnest(usage_daily.duration_buckets, EXCLUDED.duration_buckets) WITH ORDINALITY AS t(a, b, i)
        ),
        tokens_in = usage_daily.tokens_in + EXCLUDED.tokens_in,
        tokens_out = usage_daily.tokens_out + EXCLUDED.tokens_out
    """
)


async def fold_world_usage(session: AsyncSession, world_id: uuid.UUID) -> None:
    """Move a World's daily usage onto the rows with no World, before the World is deleted.

    The key's ``world_id`` would otherwise be set null on rows that already exist
    with null, and the delete would break the unique key.
    """
    await session.execute(_FOLD_WORLD, {"world_id": world_id})
    await session.execute(delete(UsageDaily).where(UsageDaily.world_id == world_id))


async def fold_graph_usage(session: AsyncSession, graph_id: uuid.UUID) -> None:
    """Fold the daily usage of every World of a Graph onto the rows with no World, before the Graph is deleted.

    Deleting the Graph deletes its Worlds, which would set each ``world_id`` null on rows that
    already exist with null, as ``fold_world_usage`` explains.
    """
    worlds = await session.scalars(text("SELECT id FROM worlds WHERE graph_id = :graph_id"), {"graph_id": graph_id})
    for world_id in worlds.all():
        await fold_world_usage(session, world_id)


@dataclass(frozen=True)
class AccessContext:
    """The request an event came from."""

    method: str
    path: str
    request_id: str
    ip: str | None = None
    user_agent: str | None = None


class AccessRecorder:
    """Writes access events, each in its own transaction, never failing the caller."""

    def __init__(self, database: Database) -> None:
        self.database = database

    async def record(
        self,
        action: AccessAction,
        context: AccessContext,
        *,
        status: int,
        user_id: uuid.UUID | None = None,
        username: str | None = None,
        via: str | None = None,
        detail: dict[str, Any] | None = None,
        refused: bool = False,
        connection_id: uuid.UUID | None = None,
        tool: str | None = None,
        dataset: str | None = None,
        llm: str | None = None,
        world_id: uuid.UUID | None = None,
        duration_ms: int | None = None,
        ok: bool | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        error: str | None = None,
        session_id: uuid.UUID | None = None,
        turn_n: int | None = None,
        step_n: int | None = None,
    ) -> None:
        """Write one event, and a tool call's ``usage_daily`` row; on failure, log ``access_record_failed``.

        ``refused`` marks a tool call the guard turned away: its outcome is ``denied``.
        """
        denied = refused or action in DENIED_ACTIONS
        event = AccessEvent(
            action=action,
            outcome=Outcome.DENIED if denied else Outcome.ALLOWED,
            user_id=user_id,
            username=username,
            via=via,
            method=context.method,
            path=context.path,
            status=status,
            ip=context.ip,
            user_agent=context.user_agent,
            request_id=context.request_id,
            detail=detail or {},
            connection_id=connection_id,
            tool=tool,
            dataset=dataset,
            llm=llm,
            world_id=world_id,
            duration_ms=duration_ms,
            ok=ok,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            error=error[:ERROR_CHARS] if error else None,
            session_id=session_id,
            turn_n=turn_n,
            step_n=step_n,
        )
        try:
            async with self.database.session() as session:
                session.add(event)
                if action is AccessAction.TOOL_CALLED and connection_id is not None and tool is not None:
                    buckets = [0] * (len(DURATION_EDGES_MS) + 1)
                    if duration_ms is not None:
                        buckets[duration_bucket(duration_ms)] = 1
                    await session.execute(
                        _ADD_USAGE,
                        {
                            "connection_id": connection_id,
                            "tool": tool,
                            "dataset": dataset,
                            "llm": llm,
                            "user_id": user_id,
                            "world_id": world_id,
                            "refused": int(refused),
                            "failed": int(ok is False),
                            "buckets": buckets,
                            "tokens_in": tokens_in or 0,
                            "tokens_out": tokens_out or 0,
                        },
                    )
        except Exception:
            log.exception("access_record_failed", action=action.value, request_id=context.request_id)

    async def record_in(
        self,
        session: AsyncSession,
        action: AccessAction,
        context: AccessContext,
        *,
        graph_id: uuid.UUID,
        user_id: uuid.UUID | None,
        model_id: uuid.UUID | None = None,
        username: str | None = None,
        via: str | None = None,
        detail: dict[str, Any] | None = None,
        status: int = 200,
    ) -> None:
        """Add a governance event to ``session``, the change's own transaction: both commit, or neither."""
        await add_governance_event(
            session,
            action,
            context,
            graph_id=graph_id,
            user_id=user_id,
            model_id=model_id,
            username=username,
            via=via,
            detail=detail,
            status=status,
        )


async def record_user_changed(
    recorder: AccessRecorder,
    context: AccessContext,
    username: str,
    detail: dict[str, Any],
    *,
    by: Principal | None = None,
    status: int = 200,
    password_set: bool = False,
) -> None:
    """Record ``user_changed``: the user named ``username`` was created or changed, ``detail`` saying how.

    ``detail`` holds ``before`` (None for a new user) and ``after``, or whatever the change was; ``password_set``
    adds that a password was given. ``by`` is the signed-in user who did it, and the event is theirs with
    ``detail.username`` naming the user changed; without one the operator did it from the shell, the event names the
    user changed and ``detail.operator`` is true::

        await record_user_changed(recorder, context, user.username, {"before": before, "after": after}, by=principal)
    """
    detail = detail | ({"password_set": True} if password_set else {})
    if by is None:
        await recorder.record(
            AccessAction.USER_CHANGED, context, status=status, username=username, detail=detail | {"operator": True}
        )
        return
    await recorder.record(
        AccessAction.USER_CHANGED,
        context,
        status=status,
        user_id=by.user_id,
        username=by.username,
        via=by.via,
        detail={"username": username} | detail,
    )


async def add_governance_event(
    session: AsyncSession,
    action: AccessAction,
    context: AccessContext,
    *,
    graph_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    model_id: uuid.UUID | None = None,
    username: str | None = None,
    via: str | None = None,
    detail: dict[str, Any] | None = None,
    status: int = 200,
) -> None:
    """Add a governance event to ``session``, and one to the day's events of the Graph and of ``model_id``; an event
    on no Graph (a proposal's policy or agent step) counts in no day.

    For work with no request, such as a load settling, as well. A model that is gone by now passes no ``model_id``.
    Left out, ``username`` is read from ``user_id``, so the event names its person as a request's would.
    """
    if username is None and user_id is not None:
        username = await session.scalar(select(User.username).where(User.id == user_id))
    session.add(
        AccessEvent(
            action=action,
            outcome=Outcome.ALLOWED,
            user_id=user_id,
            username=username,
            via=via,
            method=context.method,
            path=context.path,
            status=status,
            ip=context.ip,
            user_agent=context.user_agent,
            request_id=context.request_id,
            detail=detail or {},
            graph_id=graph_id,
        )
    )
    if graph_id is not None:
        await add_day(session, graph_id, [model_id], events=1)


@dataclass(frozen=True)
class EventPage:
    """One page of events, how many match in all, and the newest id the paging is pinned to."""

    events: list[AccessEvent]
    total: int
    until: uuid.UUID | None


async def list_sign_ins(
    session: AsyncSession, user_id: uuid.UUID, username: str, *, offset: int = 0, limit: int = 10
) -> EventPage:
    """One user's sign-ins and the failed attempts that named them, newest first."""
    where = or_(
        and_(AccessEvent.action == AccessAction.SIGN_IN, AccessEvent.user_id == user_id),
        and_(AccessEvent.action == AccessAction.SIGN_IN_FAILED, AccessEvent.username == username),
    )
    total = await session.scalar(select(func.count()).select_from(AccessEvent).where(where))
    rows = await session.scalars(
        select(AccessEvent).where(where).order_by(AccessEvent.id.desc()).offset(offset).limit(limit)
    )
    return EventPage(events=list(rows), total=total or 0, until=None)


async def list_events(
    session: AsyncSession,
    *,
    actions: Sequence[AccessAction] = (),
    outcome: Outcome | None = None,
    user_id: uuid.UUID | None = None,
    username: str | None = None,
    connection_id: uuid.UUID | None = None,
    until: uuid.UUID | None = None,
    offset: int = 0,
    limit: int = 50,
) -> EventPage:
    """Return one page of events, newest first, and the total that match.

    ``until`` pins paging to the events that existed when the first page was
    read, so new events do not shift later pages; leave it out to pin to the
    newest event now. ``username`` matches any part of the name, ignoring case.
    """
    if until is None:
        until = await session.scalar(select(AccessEvent.id).order_by(AccessEvent.id.desc()).limit(1))
    if until is None:
        return EventPage(events=[], total=0, until=None)
    where = [AccessEvent.id <= until]
    if actions:
        where.append(AccessEvent.action.in_(actions))
    if outcome is not None:
        where.append(AccessEvent.outcome == outcome)
    if user_id is not None:
        where.append(AccessEvent.user_id == user_id)
    if username:
        where.append(AccessEvent.username.icontains(username, autoescape=True))
    if connection_id is not None:
        where.append(AccessEvent.connection_id == connection_id)
    total = await session.scalar(select(func.count()).select_from(AccessEvent).where(*where))
    rows = await session.scalars(
        select(AccessEvent).where(*where).order_by(AccessEvent.id.desc()).offset(offset).limit(limit)
    )
    return EventPage(events=list(rows), total=total or 0, until=until)


EXPIRE_BATCH = 5_000


async def delete_expired_events(session: AsyncSession, keep_days: int) -> int:
    """Delete access events older than ``keep_days``, a batch at a time, and say how many went.

    Governance events are never deleted, and ``usage_daily`` is left whole, so no figure changes; ``-1``
    keeps every event. Running it twice at once is safe.
    """
    if keep_days < 0:
        return 0
    cutoff = func.now() - func.make_interval(0, 0, 0, keep_days)
    gone = 0
    while True:
        ids = (
            select(AccessEvent.id)
            .where(AccessEvent.occurred_at < cutoff, AccessEvent.action.not_in(GOVERNANCE_ACTIONS))
            .limit(EXPIRE_BATCH)
        )
        result = await session.execute(delete(AccessEvent).where(AccessEvent.id.in_(ids)))
        gone += result.rowcount or 0
        if (result.rowcount or 0) < EXPIRE_BATCH:
            return gone
