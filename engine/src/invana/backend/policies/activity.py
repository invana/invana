"""Activity: every step of the caller's runs, from the data's side, as a Dashboard and a list of Events.

Every figure is the engine's: the Dashboard counts ``run_steps`` in the window and reads the most-sent fields from
``step_fields_daily``; Events pages the steps newest first, filtered by agent, kind, state, destination, field and
time. One event carries exactly what was sent, behind a fresh sign-in::

    dash = await summary(session, principal, since=day, until=today)
    page = await events(session, principal, EventFilter(kind=StepKind.TOOL, state=StepState.REFUSED))
    one = await event(session, principal, box, step_id)     # with ``sent``, decrypted
"""

import uuid
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from invana.backend.access.auth.fresh import require_fresh
from invana.backend.access.identity.models import Principal
from invana.backend.ai.agents import Agent
from invana.backend.connectors.connections import Connection
from invana.backend.core.db import utcnow
from invana.backend.core.errors import NotFound
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.models import (
    AccessPolicy,
    Level,
    RunStep,
    StepField,
    StepFieldDaily,
    StepKind,
    StepState,
    StepText,
)

TOP_FIELDS = 10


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
    destination: str | None
    agent_id: uuid.UUID | None
    agent: str | None
    steps: int


class WriteCount(BaseModel):
    """Files one agent wrote in one place."""

    destination: str | None  # the file store
    path: str
    agent_id: uuid.UUID | None
    agent: str | None
    steps: int


class FieldCount(BaseModel):
    """How often one field was carried, to Private and to Cloud destinations."""

    target: str
    private: int
    cloud: int


class AgentCount(BaseModel):
    """One agent's runs, how many sent to Cloud, its writes and refusals in the window."""

    agent_id: uuid.UUID | None
    agent: str
    runs: int
    to_cloud: int  # runs with a step sent to a Cloud destination
    wrote: int  # file writes
    steps: int
    refused: int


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


def window(since: date | None, until: date | None) -> tuple[date, date, datetime, datetime]:
    until = until or utcnow().date()
    since = since or until - timedelta(days=29)
    start = datetime.combine(since, time.min, tzinfo=utcnow().tzinfo)
    end = datetime.combine(until + timedelta(days=1), time.min, tzinfo=utcnow().tzinfo)
    return since, until, start, end


async def summary(
    session: AsyncSession,
    principal: Principal,
    *,
    since: date | None = None,
    until: date | None = None,
    graph: Graph | None = None,
) -> Summary:
    """The caller's Dashboard: totals, sends by hour, refusals by reason, the most-sent fields and each agent."""
    since, until, start, end = window(since, until)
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
    hour = func.date_trunc("hour", RunStep.created_at)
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
    reasons = await session.execute(
        select(RunStep.refusal, side, target, Connection.name, RunStep.agent_id, Agent.name, func.count())
        .outerjoin(Connection, Connection.id == RunStep.connection_id)
        .outerjoin(Agent, Agent.id == RunStep.agent_id)
        .where(*where, refused)
        .group_by(RunStep.refusal, side, target, Connection.name, RunStep.agent_id, Agent.name)
        .order_by(func.count().desc())
    )
    writes = await session.execute(
        select(Connection.name, RunStep.name, RunStep.agent_id, Agent.name, func.count())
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
        StepFieldDaily.level != Level.HIDDEN,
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
        by_hour=[HourCount(hour=h, private=p, cloud=c) for h, p, c in hours],
        refused=[
            RefusedCount(refusal=r or "", side=sd, target=t, destination=d, agent_id=a, agent=an, steps=n)
            for r, sd, t, d, a, an, n in reasons
        ],
        writes=[WriteCount(destination=d, path=p, agent_id=a, agent=an, steps=n) for d, p, a, an, n in writes],
        fields=[FieldCount(target=t, private=int(p), cloud=int(c)) for t, p, c in top],
        agents=[
            AgentCount(
                agent_id=a,
                agent=name or ("agent deleted" if a is None else ""),
                runs=r,
                to_cloud=tc,
                wrote=w,
                steps=st,
                refused=x,
            )
            for a, name, r, tc, w, st, x in per_agent
        ],
    )


class EventFilter(BaseModel):
    """Which steps Events lists."""

    agent_id: uuid.UUID | None = None
    kind: StepKind | None = None
    state: StepState | None = None
    destination_id: uuid.UUID | None = None
    field: str | None = None  # Model.Type.field the step carried
    since: date | None = None
    until: date | None = None
    min_ms: float | None = None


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
    tokens_in: int
    tokens_out: int
    took_ms: float
    created_at: datetime
    job: str | None = None  # the agent's job policy, as it was named when listed
    cap: str | None = None  # the destination's cap
    carried: list[str] = []  # the fields it carried, Model.Type.field


class EventPage(BaseModel):
    """One page of events, newest first, and how many match."""

    events: list[EventOut]
    total: int


class SentField(BaseModel):
    """A field one step carried, at its level."""

    target: str
    level: Level
    stand_ins: int


class EventDetail(EventOut):
    """One step with its refusal's detail, the fields it carried and exactly what it sent."""

    refusal_detail: dict | None
    fields: list[SentField]
    sent: str | None  # null when its conversation's text was cleared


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
        _, _, start, end = window(f.since, f.until)
        q = q.where(RunStep.created_at >= start, RunStep.created_at < end)
    if f.field is not None:
        carried = select(StepField.step_id).where(StepField.target == f.field)
        if f.since is not None:
            carried = carried.where(StepField.day >= f.since)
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
    total = await session.scalar(select(func.count()).select_from(q.subquery()))
    rows = await session.execute(q.order_by(RunStep.id.desc()).offset(offset).limit(limit))
    found = [_event(*r) for r in rows]
    await _decorate(session, found)
    return EventPage(events=found, total=total or 0)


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


async def event(session: AsyncSession, principal: Principal, box: SecretBox, step_id: uuid.UUID) -> EventDetail:
    """One of the caller's steps with exactly what it sent; reading what was sent needs a fresh sign-in."""
    found = (await session.execute(_query(principal, EventFilter()).where(RunStep.id == step_id))).first()
    if found is None:
        raise NotFound("No such event.")
    require_fresh(principal)
    step, agent, destination = found
    kept = await session.scalar(select(StepText.text).where(StepText.step_id == step.id))
    carried = await session.scalars(select(StepField).where(StepField.step_id == step.id).order_by(StepField.target))
    out = _event(step, agent, destination)
    await _decorate(session, [out])
    return EventDetail(
        **out.model_dump(),
        refusal_detail=step.refusal_detail,
        fields=[SentField(target=c.target, level=c.level, stand_ins=c.stand_ins) for c in carried],
        sent=box.decrypt(kept)["text"] if kept else None,
    )
