"""Reading a board: every source run in one World, one by one, each a recorded run.

A source is a plan, run through ``run_plan``, so the World's Scope and guardrails
apply and the run lands in the query log. A refused or failed source fills its
panel with the issue and whom to ask; the others still read. The engine stamps
every time; Studio only formats them::

    read = await read_board(session, graph, connector, principal, board_id)
    read = await read_board(session, graph, connector, principal, board_id, world="EU", panels=["hubs"])
"""

import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal, User
from invana.backend.access.roles import Role
from invana.backend.boards.boards import board_world, named_world, own_board, world_ref
from invana.backend.boards.models import BoardRead, PanelIssue, PanelRead
from invana.backend.boards.spec import BoardIssue, BoardSpec, board_invalid
from invana.backend.connectors.guard import Guarded
from invana.backend.core.db import utcnow
from invana.backend.core.errors import InvanaError
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import PlanInvalid
from invana.backend.ontology.queryplan.log import Caller, CallerKind
from invana.backend.ontology.queryplan.run import run_plan
from invana.backend.ontology.scope.access import require_world

STALE_AFTER = timedelta(minutes=15)


async def _admins(session: AsyncSession) -> list[str]:
    """Whom to ask about a refusal: the admins, by display name."""
    names = await session.scalars(
        select(User.display_name).where(User.role == Role.ADMIN, User.is_active).order_by(User.display_name)
    )
    return list(names)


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
    ask: list[str] | None = None
    reads: list[PanelRead] = []
    for panel in spec.panels():
        if panel.source is None or (panels and panel.id not in panels):
            continue
        plan = panel.source.plan.model_copy(update={"world": w.name if w else None})
        try:
            found = await run_plan(session, graph, connector, plan, principal, caller=caller)
        except InvanaError as error:
            ask = await _admins(session) if ask is None else ask
            reads.append(
                PanelRead(
                    panel=panel.id,
                    status="refused" if isinstance(error, PlanInvalid) else "failed",
                    world=ref,
                    read_at=utcnow(),
                    took_ms=0.0,
                    run_id=error.extra.get("run_id"),
                    issue=PanelIssue(code=error.code, message=error.detail, ask=ask),
                )
            )
            continue
        reads.append(
            PanelRead(
                panel=panel.id,
                status="ok",
                world=ref,
                read_at=utcnow(),
                took_ms=found.took_ms,
                run_id=found.run_id,
                nodes=found.nodes,
                edges=found.edges,
            )
        )
    read_at = min((r.read_at for r in reads), default=utcnow())
    return BoardRead(board=board.id, world=ref, read_at=read_at, stale_at=read_at + STALE_AFTER, panels=reads)
