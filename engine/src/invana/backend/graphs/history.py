"""A Graph's history: its changes, newest first, paged like the access record, and as CSV.

The changes are the access record's events of ``GOVERNANCE_ACTIONS``, each written with its change and kept
for ever; this module only reads them back, by Graph::

    page = await graph_history(session, graph, actions=[AccessAction.MODEL_PUBLISHED], model="AirRoutes", limit=50)
    page.events[0].detail["note"], page.total, page.until      # send ``until`` back for later pages

``model`` matches the events whose detail names the model (a model made, published, repaired or deleted, a draft
started or discarded, a load written or undone). ``history_csv`` writes every match, not a page.
"""

import csv
import io
import json
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import User
from invana.backend.access.record.recorder import GOVERNANCE_ACTIONS, AccessAction, AccessEvent, EventPage
from invana.backend.graphs.graphs import Graph

CSV_COLUMNS = ("when", "action", "who", "via", "detail")


def _where(
    graph: Graph, actions: Sequence[AccessAction], model: str | None, until: uuid.UUID
) -> list:  # SQLAlchemy clauses
    allowed = [a for a in actions if a in GOVERNANCE_ACTIONS] if actions else list(GOVERNANCE_ACTIONS)
    where = [AccessEvent.graph_id == graph.id, AccessEvent.id <= until, AccessEvent.action.in_(allowed)]
    if model:
        where.append(AccessEvent.detail["model"].as_string() == model)
    return where


async def _newest(session: AsyncSession, graph: Graph) -> uuid.UUID | None:
    return await session.scalar(
        select(AccessEvent.id).where(AccessEvent.graph_id == graph.id).order_by(AccessEvent.id.desc()).limit(1)
    )


async def graph_history(
    session: AsyncSession,
    graph: Graph,
    *,
    actions: Sequence[AccessAction] = (),
    model: str | None = None,
    until: uuid.UUID | None = None,
    offset: int = 0,
    limit: int = 50,
) -> EventPage:
    """One page of ``graph``'s changes, newest first, and how many match in all.

    ``until`` pins paging to the events that existed when the first page was read; left out, it is the newest now.
    """
    until = until or await _newest(session, graph)
    if until is None:
        return EventPage(events=[], total=0, until=None)
    where = _where(graph, actions, model, until)
    total = await session.scalar(select(func.count()).select_from(AccessEvent).where(*where))
    rows = await session.scalars(
        select(AccessEvent).where(*where).order_by(AccessEvent.id.desc()).offset(offset).limit(limit)
    )
    return EventPage(events=list(rows), total=total or 0, until=until)


async def history_csv(
    session: AsyncSession, graph: Graph, *, actions: Sequence[AccessAction] = (), model: str | None = None
) -> str:
    """Every change that matches, newest first, as CSV: ``when``, ``action``, ``who``, ``via``, ``detail``."""
    until = await _newest(session, graph)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    if until is not None:
        # A change recorded without a username, such as a load that settled, reads it from its user.
        rows = await session.stream(
            select(AccessEvent, User.username)
            .outerjoin(User, User.id == AccessEvent.user_id)
            .where(*_where(graph, actions, model, until))
            .order_by(AccessEvent.id.desc())
        )
        async for e, username in rows:
            writer.writerow(
                [
                    e.occurred_at.isoformat(),
                    e.action.value,
                    e.username or username or "",
                    e.via or "",
                    json.dumps(e.detail, sort_keys=True, default=str),
                ]
            )
    return out.getvalue()
