"""Activity: every step of the caller's runs, from the data's side, as a Dashboard and a list of Events.

Every figure is the engine's: the Dashboard counts ``run_steps`` in the window and reads the most-sent fields from
``step_fields_daily``; Events pages the steps newest first, filtered by agent, kind, state, destination, field and
time, and exports them as CSV. One event carries exactly what was sent, behind a fresh sign-in::

    dash = await summary(session, principal, since=day, until=today)
    page = await events(session, principal, EventFilter(kind=StepKind.TOOL, state=StepState.REFUSED))
    one = await event(session, principal, box, step_id)     # with ``sent``, decrypted
    names = await fields(session, principal, EventFilter(since=day))       # every field those steps carried
    text = await export(session, principal, EventFilter(agent_id=agent))   # CSV, never a value
"""

import csv
import io
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel
from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import array_agg
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from invana.backend.access.auth.fresh import require_fresh
from invana.backend.access.identity.models import Principal
from invana.backend.ai.agents import Agent
from invana.backend.ai.sessions import Turn
from invana.backend.ai.tools.files import undo_state
from invana.backend.ai.tools.requests import State, ToolRequest
from invana.backend.connectors.connections import Connection
from invana.backend.core.db import utcnow
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.errors import ActivityTooMany
from invana.backend.policies.models import (
    AccessPolicy,
    AttachedAs,
    Level,
    PolicyAttachment,
    PolicyModel,
    RunStep,
    StepField,
    StepFieldDaily,
    StepKind,
    StepState,
    StepText,
)

TOP_FIELDS = 10
EXPORT_MAX = 100_000
EXPORT_BATCH = 1_000


class Totals(BaseModel):
    """The window's headline counts."""

    runs: int
    steps: int
    sent_to_cloud: int
    files_written: int
    refused: int
    tokens_in: int
    tokens_out: int


class HourCount(BaseModel):
    """Steps sent in one hour, to Private and to Cloud destinations."""

    hour: datetime
    private: int
    cloud: int


class RefusedCount(BaseModel):
    """Refused steps for one reason, on one target, by one agent, at one destination."""

    refusal: str  # access.* code
    side: str | None  # job · cap · people · settings
    target: str | None  # the field, path or tool refused
    destination_id: uuid.UUID | None
    destination: str | None
    agent_id: uuid.UUID | None
    agent: str | None
    steps: int
    last_run_id: uuid.UUID | None  # the run of the latest of those steps


class WriteCount(BaseModel):
    """Files one agent wrote in one place."""

    destination: str | None  # the file store
    path: str
    agent_id: uuid.UUID | None
    agent: str | None
    steps: int
    last_at: datetime  # the latest write


class FieldCount(BaseModel):
    """How often one field was carried, to Private and to Cloud destinations."""

    target: str
    private: int
    cloud: int
    capped_private: bool  # a step to a Private destination was refused at this field by its cap
    capped_cloud: bool  # a step to a Cloud destination was refused at this field by its cap


class AgentCount(BaseModel):
    """One agent's runs, how many sent to Cloud, its writes and refusals in the window; zero when it has no steps."""

    agent_id: uuid.UUID | None
    agent: str
    runs: int
    to_cloud: int  # runs with a step sent to a Cloud destination
    wrote: int  # file writes
    steps: int
    refused: int
    sees_nothing: bool  # it has no job


class Summary(BaseModel):
    """The Dashboard for a window of days."""

    since: date
    until: date
    totals: Totals
    by_hour: list[HourCount]
    refused: list[RefusedCount]
    writes: list[WriteCount]
    fields: list[FieldCount]
    agents: list[AgentCount]


def zone(tz: str | None) -> ZoneInfo | None:
    """The time zone named ``tz`` (``Asia/Kolkata``); ``None`` for none, read as UTC. A name it does not know is
    ``ValidationFailed``."""
    if not tz:
        return None
    try:
        return ZoneInfo(tz)
    except ZoneInfoNotFoundError, ValueError:
        raise ValidationFailed(f"{tz!r} is not a time zone; name one such as Europe/London.") from None


def window(since: date | None, until: date | None, tz: ZoneInfo | None = None) -> tuple[date, date, datetime, datetime]:
    """The days ``since`` to ``until``, both whole, as the person's days in ``tz`` (UTC without one): from the
    midnight that starts ``since`` to the one that ends ``until``; ``until`` today there, ``since`` 30 days back."""
    local = tz or UTC
    until = until or utcnow().astimezone(local).date()
    since = since or until - timedelta(days=29)
    start = datetime.combine(since, time.min, tzinfo=local)
    end = datetime.combine(until + timedelta(days=1), time.min, tzinfo=local)
    return since, until, start, end


def every_hour(start: datetime, end: datetime, counted: dict[int, tuple[int, int]], local: ZoneInfo) -> list[HourCount]:
    """Each hour from ``start`` to ``end`` in ``local``, by its number since ``start``; an hour with nothing sent is
    zero."""
    hours, n, at = [], 0, start.astimezone(UTC)
    while at < end:
        private, cloud = counted.get(n, (0, 0))
        hours.append(HourCount(hour=at.astimezone(local), private=private, cloud=cloud))
        n, at = n + 1, at + timedelta(hours=1)
    return hours


async def summary(
    session: AsyncSession,
    principal: Principal,
    *,
    since: date | None = None,
    until: date | None = None,
    graph: Graph | None = None,
    tz: ZoneInfo | None = None,
) -> Summary:
    """The caller's Dashboard: totals, sends by hour, refusals by reason, the most-sent fields and each agent. Days
    and hours are the person's in ``tz`` (UTC without one); every hour of the window is in ``by_hour``."""
    local = tz or ZoneInfo("UTC")
    since, until, start, end = window(since, until, local)
    where = [RunStep.user_id == principal.user_id, RunStep.created_at >= start, RunStep.created_at < end]
    if graph is not None:
        where.append(RunStep.graph_id == graph.id)
    sent = RunStep.state == StepState.SENT
    refused = RunStep.state == StepState.REFUSED
    row = (
        await session.execute(
            select(
                func.count(func.distinct(RunStep.session_id)),
                func.count(),
                func.count().filter(sent, RunStep.private.is_(False)),
                func.count().filter(sent, RunStep.kind == StepKind.FILE_WRITE),
                func.count().filter(refused),
                func.coalesce(func.sum(RunStep.tokens_in), 0),
                func.coalesce(func.sum(RunStep.tokens_out), 0),
            ).where(*where)
        )
    ).one()
    # The hour since the window's first midnight: the person's hours, half-hour zones too, with no zone name the
    # database must know (it may not know an alias such as Asia/Calcutta).
    hour = func.floor(func.extract("epoch", RunStep.created_at - start) / 3600)
    hours = await session.execute(
        select(
            hour,
            func.count().filter(RunStep.private.is_(True)),
            func.count().filter(RunStep.private.is_(False)),
        )
        .where(*where, sent, RunStep.kind.in_([StepKind.LLM, StepKind.TOOL]))
        .group_by(hour)
        .order_by(hour)
    )
    side, target = RunStep.refusal_detail["side"].astext, RunStep.refusal_detail["target"].astext
    latest_run = array_agg(RunStep.session_id, order_by=RunStep.created_at.desc())[1]
    reasons = await session.execute(
        select(
            RunStep.refusal,
            side,
            target,
            RunStep.connection_id,
            Connection.name,
            RunStep.agent_id,
            Agent.name,
            func.count(),
            latest_run,
        )
        .outerjoin(Connection, Connection.id == RunStep.connection_id)
        .outerjoin(Agent, Agent.id == RunStep.agent_id)
        .where(*where, refused)
        .group_by(RunStep.refusal, side, target, RunStep.connection_id, Connection.name, RunStep.agent_id, Agent.name)
        .order_by(func.count().desc())
    )
    capped = {
        (t, bool(p))
        for t, p in await session.execute(
            select(target, RunStep.private)
            .where(*where, refused, RunStep.refusal == "access.field", side == "cap", target.is_not(None))
            .distinct()
        )
    }
    writes = await session.execute(
        select(Connection.name, RunStep.name, RunStep.agent_id, Agent.name, func.count(), func.max(RunStep.created_at))
        .outerjoin(Connection, Connection.id == RunStep.connection_id)
        .outerjoin(Agent, Agent.id == RunStep.agent_id)
        .where(*where, sent, RunStep.kind == StepKind.FILE_WRITE)
        .group_by(Connection.name, RunStep.name, RunStep.agent_id, Agent.name)
        .order_by(func.count().desc())
    )
    mine = select(Agent.id).where(Agent.user_id == principal.user_id)
    daily = [
        StepFieldDaily.day >= since,
        StepFieldDaily.day <= until,
        StepFieldDaily.agent_id.in_(mine),
        StepFieldDaily.level.not_in((Level.SEALED, Level.HIDDEN)),
    ]
    if graph is not None:
        daily.append(StepFieldDaily.graph_id == graph.id)
    carried = func.sum(StepFieldDaily.steps)
    top = await session.execute(
        select(
            StepFieldDaily.target,
            func.coalesce(func.sum(StepFieldDaily.steps).filter(StepFieldDaily.private.is_(True)), 0),
            func.coalesce(func.sum(StepFieldDaily.steps).filter(StepFieldDaily.private.is_not(True)), 0),
        )
        .where(*daily, StepFieldDaily.connection_id.is_not(None))
        .group_by(StepFieldDaily.target)
        .order_by(carried.desc(), StepFieldDaily.target)
        .limit(TOP_FIELDS)
    )
    per_agent = await session.execute(
        select(
            RunStep.agent_id,
            Agent.name,
            func.count(func.distinct(RunStep.session_id)),
            func.count(func.distinct(RunStep.session_id)).filter(sent, RunStep.private.is_(False)),
            func.count().filter(sent, RunStep.kind == StepKind.FILE_WRITE),
            func.count(),
            func.count().filter(refused),
        )
        .outerjoin(Agent, Agent.id == RunStep.agent_id)
        .where(*where)
        .group_by(RunStep.agent_id, Agent.name)
        .order_by(func.count().desc())
    )
    counted = [
        AgentCount(
            agent_id=a,
            agent=name or ("agent deleted" if a is None else ""),
            runs=r,
            to_cloud=tc,
            wrote=w,
            steps=st,
            refused=x,
            sees_nothing=False,
        )
        for a, name, r, tc, w, st, x in per_agent
    ]
    return Summary(
        since=since,
        until=until,
        totals=Totals(
            runs=row[0],
            steps=row[1],
            sent_to_cloud=row[2],
            files_written=row[3],
            refused=row[4],
            tokens_in=row[5],
            tokens_out=row[6],
        ),
        by_hour=every_hour(start, end, {int(h): (p, c) for h, p, c in hours}, local),
        refused=[
            RefusedCount(
                refusal=r or "",
                side=sd,
                target=t,
                destination_id=di,
                destination=d,
                agent_id=a,
                agent=an,
                steps=n,
                last_run_id=run,
            )
            for r, sd, t, di, d, a, an, n, run in reasons
        ],
        writes=[
            WriteCount(destination=d, path=p, agent_id=a, agent=an, steps=n, last_at=at)
            for d, p, a, an, n, at in writes
        ],
        fields=[
            FieldCount(
                target=t,
                private=int(p),
                cloud=int(c),
                capped_private=(t, True) in capped,
                capped_cloud=(t, False) in capped,
            )
            for t, p, c in top
        ],
        agents=await _every_agent(session, principal, graph, counted),
    )


async def _every_agent(
    session: AsyncSession, principal: Principal, graph: Graph | None, counted: list[AgentCount]
) -> list[AgentCount]:
    """``counted`` with each agent marked when it has no job, then a zero row for every other agent of the person.

    With ``graph``, the zero rows are the agents the Overview keeps: those whose job is the built-in policy or has a
    model in that Graph, and those with no job.
    """
    job = and_(PolicyAttachment.agent_id == Agent.id, PolicyAttachment.kind == AttachedAs.JOB)
    q = (
        select(Agent.id, Agent.name, PolicyAttachment.policy_id)
        .outerjoin(PolicyAttachment, job)
        .where(Agent.user_id == principal.user_id)
        .order_by(Agent.name)
    )
    every = {a: (name, p) for a, name, p in await session.execute(q)}
    if graph is not None:
        in_graph = exists().where(PolicyModel.policy_id == PolicyAttachment.policy_id, PolicyModel.graph_id == graph.id)
        builtin = exists().where(AccessPolicy.id == PolicyAttachment.policy_id, AccessPolicy.builtin)
        kept = {
            a
            for (a,) in await session.execute(
                select(Agent.id)
                .outerjoin(PolicyAttachment, job)
                .where(Agent.user_id == principal.user_id, or_(PolicyAttachment.policy_id.is_(None), builtin, in_graph))
            )
        }
    else:
        kept = set(every)
    for c in counted:
        c.sees_nothing = c.agent_id in every and every[c.agent_id][1] is None
    seen = {c.agent_id for c in counted}
    zero = [
        AgentCount(agent_id=a, agent=name, runs=0, to_cloud=0, wrote=0, steps=0, refused=0, sees_nothing=p is None)
        for a, (name, p) in every.items()
        if a in kept and a not in seen
    ]
    return counted + zero


class EventFilter(BaseModel):
    """Which steps Events lists."""

    agent_id: uuid.UUID | None = None
    kind: StepKind | None = None
    state: StepState | None = None
    destination_id: uuid.UUID | None = None
    field: str | None = None  # Model.Type.field the step carried
    since: date | None = None
    until: date | None = None
    tz: ZoneInfo | None = None  # whose days since and until are; UTC without one
    min_ms: float | None = None

    model_config = {"arbitrary_types_allowed": True}


class EventOut(BaseModel):
    """One step, as Events lists it."""

    id: uuid.UUID
    run_id: uuid.UUID | None
    turn_n: int | None
    agent_id: uuid.UUID | None
    agent: str | None
    kind: StepKind
    name: str
    destination: str | None
    private: bool | None
    state: StepState
    refusal: str | None
    rows: int | None  # the rows a query step answered; null for any other kind
    tokens_in: int
    tokens_out: int
    took_ms: float
    created_at: datetime
    job: str | None = None  # the agent's job policy, as it was named when listed
    cap: str | None = None  # the destination's cap
    carried: list[str] = []  # the fields it carried, Model.Type.field


class EventPage(BaseModel):
    """One page of events, newest first, how many steps match and in how many runs."""

    events: list[EventOut]
    total: int
    runs: int


class SentField(BaseModel):
    """A field one step carried, at its level."""

    target: str
    level: Level
    stand_ins: int


class EventDetail(EventOut):
    """One step with its refusal's detail, the fields it carried and exactly what it sent."""

    refusal_detail: dict | None
    fields: list[SentField]
    sent: str | None  # empty when it failed before leaving; null when refused, waiting or its text was cleared
    waiting: bool  # its call waits for approval, so nothing is sent yet
    question: str | None  # the turn's question; null once its run is deleted
    asked_at: datetime | None
    undo: Literal["can", "done", "expired"] | None = None  # an agent's sent write; null for any other step


def _query(principal: Principal, f: EventFilter) -> Select:
    q = (
        select(RunStep, Agent.name, Connection.name)
        .outerjoin(Agent, Agent.id == RunStep.agent_id)
        .outerjoin(Connection, Connection.id == RunStep.connection_id)
        .where(RunStep.user_id == principal.user_id)
    )
    if f.agent_id is not None:
        q = q.where(RunStep.agent_id == f.agent_id)
    if f.kind is not None:
        q = q.where(RunStep.kind == f.kind)
    if f.state is not None:
        q = q.where(RunStep.state == f.state)
    if f.destination_id is not None:
        q = q.where(RunStep.connection_id == f.destination_id)
    if f.min_ms is not None:
        q = q.where(RunStep.took_ms >= f.min_ms)
    if f.since is not None or f.until is not None:
        _, _, start, end = window(f.since, f.until, f.tz)
        q = q.where(RunStep.created_at >= start, RunStep.created_at < end)
    if f.field is not None:
        carried = select(StepField.step_id).where(StepField.target == f.field)
        if f.since is not None:  # step_fields is partitioned by the UTC day
            first = window(f.since, f.until, f.tz)[2].astimezone(UTC).date()
            carried = carried.where(StepField.day >= first)
        q = q.where(RunStep.id.in_(carried))
    return q


def _event(step: RunStep, agent: str | None, destination: str | None) -> EventOut:
    return EventOut(
        id=step.id,
        run_id=step.session_id,
        turn_n=step.turn_n,
        agent_id=step.agent_id,
        agent=agent if step.agent_id else None,
        kind=step.kind,
        name=step.name,
        destination=destination,
        private=step.private,
        state=step.state,
        refusal=step.refusal,
        rows=step.rows,
        tokens_in=step.tokens_in,
        tokens_out=step.tokens_out,
        took_ms=step.took_ms,
        created_at=step.created_at,
    )


async def events(
    session: AsyncSession, principal: Principal, f: EventFilter, *, offset: int = 0, limit: int = 50
) -> EventPage:
    """The caller's steps, newest first, filtered and paged by the engine."""
    q = _query(principal, f)
    matched = q.subquery()
    total, runs = (await session.execute(select(func.count(), func.count(func.distinct(matched.c.session_id))))).one()
    rows = await session.execute(q.order_by(RunStep.id.desc()).offset(offset).limit(limit))
    found = [_event(*r) for r in rows]
    await _decorate(session, found)
    return EventPage(events=found, total=total, runs=runs)


async def fields(session: AsyncSession, principal: Principal, f: EventFilter) -> list[str]:
    """Every field the steps Events lists for ``f`` carried, by name: what its field filter can name."""
    steps = _query(principal, f).with_only_columns(RunStep.id)
    carried = select(StepField.target).where(StepField.step_id.in_(steps)).distinct().order_by(StepField.target)
    return list(await session.scalars(carried))


EXPORT_COLUMNS = [
    "created_at",
    "run_id",
    "turn_n",
    "agent",
    "kind",
    "name",
    "destination",
    "private",
    "state",
    "refusal",
    "rows",
    "tokens_in",
    "tokens_out",
    "took_ms",
    "job",
    "cap",
    "carried",
]


async def export(session: AsyncSession, principal: Principal, f: EventFilter) -> str:
    """Every step Events lists for ``f``, newest first, as CSV: the row's columns, never a value or what was sent.

    Over ``EXPORT_MAX`` steps is ``activity.too_many``: narrow the filters.
    """
    q = _query(principal, f)
    total = await session.scalar(select(func.count()).select_from(q.subquery())) or 0
    if total > EXPORT_MAX:
        raise ActivityTooMany(f"{total:,} steps match; export at most {EXPORT_MAX:,}. Narrow the filters.")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(EXPORT_COLUMNS)
    for offset in range(0, total, EXPORT_BATCH):
        rows = await session.execute(q.order_by(RunStep.id.desc()).offset(offset).limit(EXPORT_BATCH))
        page = [_event(*r) for r in rows]
        await _decorate(session, page)
        for e in page:
            row = e.model_dump()
            row["created_at"] = e.created_at.isoformat()
            row["carried"] = ";".join(e.carried)
            w.writerow(["" if row[c] is None else row[c] for c in EXPORT_COLUMNS])
    return out.getvalue()


async def _decorate(session: AsyncSession, found: list[EventOut]) -> None:
    """Add each event's carried fields and its job's and cap's names, in two queries for the page."""
    ids = [e.id for e in found]
    if not ids:
        return
    carried: dict[uuid.UUID, list[str]] = {}
    for step_id, target in await session.execute(
        select(StepField.step_id, StepField.target).where(StepField.step_id.in_(ids)).order_by(StepField.target)
    ):
        carried.setdefault(step_id, []).append(target)
    job, cap = aliased(AccessPolicy), aliased(AccessPolicy)
    names = {
        i: (j, c)
        for i, j, c in await session.execute(
            select(RunStep.id, job.name, cap.name)
            .outerjoin(job, job.id == RunStep.job_policy_id)
            .outerjoin(cap, cap.id == RunStep.cap_policy_id)
            .where(RunStep.id.in_(ids))
        )
    }
    for e in found:
        e.carried = carried.get(e.id, [])
        e.job, e.cap = names.get(e.id, (None, None))


async def listed(session: AsyncSession, principal: Principal, step_id: uuid.UUID) -> EventOut:
    """One of the caller's steps as Events lists it."""
    found = (await session.execute(_query(principal, EventFilter()).where(RunStep.id == step_id))).first()
    if found is None:
        raise NotFound("No such event.")
    out = _event(*found)
    await _decorate(session, [out])
    return out


def _sent(kept: dict[str, str]) -> str:
    """A step's kept text whole: what it sent, then what went beside it, an LLM's tools."""
    return "\n".join(filter(None, [kept["text"], kept.get("beside")]))


async def event(session: AsyncSession, principal: Principal, box: SecretBox, step_id: uuid.UUID) -> EventDetail:
    """One of the caller's steps with exactly what it sent, nothing for a refused one or one that waits for approval;
    reading what was sent needs a fresh sign-in."""
    found = (await session.execute(_query(principal, EventFilter()).where(RunStep.id == step_id))).first()
    if found is None:
        raise NotFound("No such event.")
    require_fresh(principal)
    step, agent, destination = found
    pending = exists().where(ToolRequest.step_id == step.id, ToolRequest.state == State.PENDING)
    waiting = step.state is StepState.OPEN and bool(await session.scalar(select(pending)))
    kept = None
    if step.state is not StepState.REFUSED and not waiting:  # the text of either is what it would send
        kept = await session.scalar(select(StepText.text).where(StepText.step_id == step.id))
    carried = await session.scalars(select(StepField).where(StepField.step_id == step.id).order_by(StepField.target))
    asked = (
        await session.execute(
            select(Turn.question, Turn.created_at).where(Turn.session_id == step.session_id, Turn.n == step.turn_n)
        )
    ).first()
    out = _event(step, agent, destination)
    await _decorate(session, [out])
    return EventDetail(
        **out.model_dump(),
        refusal_detail=step.refusal_detail,
        fields=[SentField(target=c.target, level=c.level, stand_ins=c.stand_ins) for c in carried],
        sent=_sent(box.decrypt(kept)) if kept else None,
        waiting=waiting,
        question=asked[0] if asked else None,
        asked_at=asked[1] if asked else None,
        undo=await undo_state(session, step),
    )
