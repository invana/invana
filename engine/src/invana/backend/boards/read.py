"""Reading a board: every source run in one World, one by one, each a recorded run.

A source is a plan, run through ``run_plan``, so the World's Scope and guardrails
apply and the run lands in the query log. A refused or failed source fills its
panel with the issue and whom to ask; the others still read. The engine stamps
every time; Studio only formats them. A settled read stamps the reader's
``board_reads`` row, which Home reads::

    read = await read_board(session, graph, connector, principal, board_id)
    read = await read_board(session, graph, connector, principal, board_id, world="EU", panels=["hubs"])
"""

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal, User
from invana.backend.access.roles import Role
from invana.backend.boards.boards import board_world, named_world, own_board, world_ref
from invana.backend.boards.models import (
    BoardLastRead,
    BoardRead,
    LitRead,
    PanelIssue,
    PanelRead,
    RefRead,
    StepRead,
    StoryRead,
)
from invana.backend.boards.spec import REFERENCE, AggregateSource, BoardIssue, BoardSpec, board_invalid
from invana.backend.boards.story import Story
from invana.backend.connectors.guard import Guarded
from invana.backend.core.config import get_settings
from invana.backend.core.db import utcnow
from invana.backend.core.errors import InvanaError
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import PlanInvalid, plan_invalid
from invana.backend.ontology.models.base import Geo
from invana.backend.ontology.queryplan.aggregate import run_aggregate
from invana.backend.ontology.queryplan.log import Caller, CallerKind
from invana.backend.ontology.queryplan.run import run_plan
from invana.backend.ontology.scope.access import require_world
from invana.backend.ontology.scope.guardrails import GuardrailRule
from invana.backend.ontology.scope.scope import PlanNode, WorldScope, world_scope

STALE_AFTER = timedelta(minutes=15)


async def _admins(session: AsyncSession) -> list[str]:
    """Whom to ask about a refusal: the admins, by display name."""
    names = await session.scalars(
        select(User.display_name).where(User.role == Role.ADMIN, User.is_active).order_by(User.display_name)
    )
    return list(names)


def _refs(text: str, reads: dict[str, PanelRead]) -> list[RefRead]:
    """Each distinct reference in ``text`` resolved from the panel reads: its value, its row's group, and its status."""
    found: list[RefRead] = []
    for match in REFERENCE.finditer(text):
        written, (panel, n, key) = match.group(0)[1:-1], match.groups()
        if any(r.ref == written for r in found):
            continue
        read = reads.get(panel)
        row = read.rows[int(n or 1) - 1] if read and read.status == "ok" and int(n or 1) <= len(read.rows) else None
        if read is None or read.status != "ok":
            found.append(RefRead(ref=written, panel=panel, value=None, group=None, status="refused"))
        elif row is None:
            found.append(RefRead(ref=written, panel=panel, value=None, group=None, status="missing"))
        else:
            value = row.group if key == "group" else row.measures.get(key)
            found.append(RefRead(ref=written, panel=panel, value=value, group=row.group, status="ok"))
    return found


def _read_story(story: Story, reads: dict[str, PanelRead]) -> StoryRead:
    """``story`` resolved from the panel reads: each caption's references, and the records each focus lights."""
    steps = []
    for step in story.steps:
        read = reads.get(step.panel)
        rows = step.focus.rows if step.focus else []
        lit = None
        if rows:
            ok = read is not None and read.status == "ok"
            held = [*(n.id for n in read.nodes), *(str(r.group) for r in read.rows)] if ok and read else []
            ids = [held[n - 1] for n in rows if n <= len(held)]
            lit = LitRead(panel=step.panel, ids=ids, missing=len(rows) - len(ids))
        gone = bool(rows) and not lit.ids if lit else False
        steps.append(StepRead(step=step.id, refs=_refs(step.caption, reads), lit=lit, status="gone" if gone else "ok"))
    return StoryRead(title=story.title, steps=steps)


def _placed(ws: WorldScope, nodes: list[PlanNode], run_id: str) -> dict[str, Any]:
    """A map's placing: each type's ``geo`` and how many nodes lack a value; a guarded ``geo`` refuses the panel."""
    geo: dict[str, Geo] = {}
    for type_name in sorted({n.type for n in nodes}):
        t = ws.nodes.get(type_name)
        if t is None or t.geo is None:
            continue
        if ws.geo_guarded(t, GuardrailRule.MASKED, GuardrailRule.NEVER_LEAVES):
            refused = plan_invalid("plan.guarded", f"{type_name}'s position is guarded here, so a map cannot place it.")
            refused.extra["run_id"] = run_id
            raise refused
        geo[type_name] = Geo(lat=t.geo[0].name, lon=t.geo[1].name)
    unplaced = sum(
        1
        for n in nodes
        if n.type not in geo
        or n.properties.get(geo[n.type].lat or "") is None
        or n.properties.get(geo[n.type].lon or "") is None
    )
    return {"geo": geo, "unplaced": unplaced}


async def _stamp(session: AsyncSession, principal: Principal, board_id: uuid.UUID, world_id: uuid.UUID | None) -> None:
    """Record that ``principal`` read the board just now, in ``world_id``."""
    now = utcnow()
    stamp = insert(BoardLastRead).values(user_id=principal.user_id, board_id=board_id, read_at=now, world_id=world_id)
    await session.execute(
        stamp.on_conflict_do_update(
            index_elements=[BoardLastRead.user_id, BoardLastRead.board_id], set_={"read_at": now, "world_id": world_id}
        )
    )


async def read_board(
    session: AsyncSession,
    graph: Graph,
    connector: Guarded,
    principal: Principal,
    board_id: uuid.UUID,
    *,
    world: str | None = None,
    panels: list[str] | None = None,
) -> BoardRead:
    """Read the board's sources in its World, or in ``world``; ``panels`` reads only those."""
    board = await own_board(session, graph, principal, board_id)
    w = await named_world(session, graph, world) if world is not None else await board_world(session, board)
    await require_world(session, graph, w, principal)
    spec = BoardSpec.model_validate(board.spec)
    if panels:
        held = {p.id for p in spec.panels()}
        missing = [
            BoardIssue(code="board.unknown_panel", where=f"panel[{i}]", message=f"The board holds no panel {p!r}.")
            for i, p in enumerate(panels)
            if p not in held
        ]
        if missing:
            raise board_invalid(missing)
    caller = Caller(kind=CallerKind.API_KEY if principal.via == "api_key" else CallerKind.USER, id=principal.user_id)
    ref = world_ref(w)
    name = w.name if w else None
    ask: list[str] | None = None
    reads: dict[str, PanelRead] = {}
    narratives = [p for p in spec.panels() if p.kind == "narrative" and (not panels or p.id in panels)]
    wanted = set(panels) if panels else None
    if wanted is not None:  # a narrative needs the panels its references name
        for narrative in narratives:
            wanted |= {f.group(1) for f in REFERENCE.finditer(str(narrative.options.get("text", "")))}
    for panel in spec.panels():
        if panel.source is None or (wanted is not None and panel.id not in wanted):
            continue
        try:
            if isinstance(panel.source, AggregateSource):
                found = await run_aggregate(
                    session, graph, connector, panel.source.aggregate(name), principal, caller=caller
                )
                shown = {"rows": found.rows, "groups": found.groups}
            else:
                plan = panel.source.plan.model_copy(update={"world": name})
                found = await run_plan(session, graph, connector, plan, principal, caller=caller)
                shown = {"nodes": found.nodes, "edges": found.edges}
                if panel.kind == "map":
                    shown |= _placed(await world_scope(session, graph, name, principal), found.nodes, found.run_id)
        except InvanaError as error:
            ask = await _admins(session) if ask is None else ask
            reads[panel.id] = PanelRead(
                panel=panel.id,
                status="refused" if isinstance(error, PlanInvalid) else "failed",
                world=ref,
                read_at=utcnow(),
                took_ms=0.0,
                run_id=error.extra.get("run_id"),
                issue=PanelIssue(code=error.code, message=error.detail, ask=ask),
            )
            continue
        reads[panel.id] = PanelRead(
            panel=panel.id,
            status="ok",
            world=ref,
            read_at=utcnow(),
            took_ms=found.took_ms,
            run_id=found.run_id,
            **shown,
        )
    for narrative in narratives:
        reads[narrative.id] = PanelRead(
            panel=narrative.id,
            status="ok",
            world=ref,
            read_at=utcnow(),
            took_ms=0.0,
            run_id=None,
            refs=_refs(str(narrative.options.get("text", "")), reads),
        )
    done = [reads[p.id] for p in spec.panels() if p.id in reads]
    mapped = any(p.kind == "map" for p in spec.panels())
    read_at = min((r.read_at for r in done), default=utcnow())
    told = _read_story(Story.model_validate(board.story), reads) if board.story and not panels else None
    await _stamp(session, principal, board.id, w.id if w else None)
    return BoardRead(
        board=board.id,
        world=ref,
        read_at=read_at,
        stale_at=read_at + STALE_AFTER,
        panels=done,
        story=told,
        map_basemap=get_settings().map_basemap if mapped else None,
    )
