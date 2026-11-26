"""Home: what a person sees when they sign in, composed from the engine's own facts.

Everything is the caller's own, newest first, and leaves out a Graph or board in a
World the caller may not use: their places (``places.py``), their board reads, the
drafts open in those Graphs, and what changed in each Graph since the visit before
this one. Nothing is pinged or derived in Studio; a connection's reachability is
its last stored check::

    out = await home(session, principal)
    out.continue_    # HomeContinue(graph="airways", place=PlaceOut(label="Explore › Hubs", ...)) or None
    out.changed      # [HomeChange(kind="load", title="airports.csv", detail="written · 3 created · ...", ...)]
"""

# ruff: noqa: RUF002, RUF003 — labels are joined with ›, as Studio's breadcrumb is

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.boards.boards import world_ref
from invana.backend.boards.models import Board, BoardLastRead, WorldRef
from invana.backend.connectors.connections import Connection
from invana.backend.graphdata.loads import Load
from invana.backend.graphs.graphs import Graph
from invana.backend.home.places import PlaceOut, UserPlace, place_out
from invana.backend.ontology.models.base import Model, ModelVersion, VersionState
from invana.backend.ontology.scope.access import usable_world_ids
from invana.backend.ontology.scope.world import World

LIMIT = 10


class HomeContinue(BaseModel):
    """Where the caller was last: a Graph and the place in it."""

    graph: str
    place: PlaceOut


class HomeGraph(BaseModel):
    """A Graph the caller has been in."""

    name: str
    connection_kind: str
    place: PlaceOut
    reachable: bool | None  # the connection's last check; null when never checked
    last_read_at: datetime | None  # the caller's latest board read in it


class HomeBoard(BaseModel):
    """One of the caller's boards, by its last read."""

    id: uuid.UUID
    title: str
    graph: str
    world: WorldRef  # the World it was last read in
    read_at: datetime


class HomeDraft(BaseModel):
    """An open draft."""

    graph: str
    model: str
    number: int
    changes: int  # staged against the active version
    edited_at: datetime | None


class HomeChange(BaseModel):
    """Something that happened in a Graph since the caller's visit before this one."""

    kind: Literal["load", "stale_boards", "published"]
    title: str
    detail: str
    graph: str
    at: datetime


class HomeOut(BaseModel):
    """Everything Home shows."""

    model_config = ConfigDict(populate_by_name=True)

    continue_: HomeContinue | None = Field(alias="continue")
    graphs: list[HomeGraph]
    boards: list[HomeBoard]
    drafts: list[HomeDraft]
    changed: list[HomeChange]
    returning: bool  # the caller has any place


def _load_detail(load: Load) -> str:
    return f"{load.state.value} · {load.created} created · {load.updated} updated · {load.refused} refused"


async def _changed(session: AsyncSession, principal: Principal, graph: Graph, since: datetime) -> list[HomeChange]:
    """Loads finished and versions published in ``graph`` after ``since``, and the boards the loads left stale."""
    loads = list(
        await session.scalars(
            select(Load)
            .where(Load.graph_id == graph.id, Load.finished_at > since)
            .order_by(Load.finished_at.desc())
            .limit(LIMIT)
        )
    )
    found = [
        HomeChange(kind="load", title=load.source, detail=_load_detail(load), graph=graph.name, at=load.finished_at)  # type: ignore[arg-type]
        for load in loads
    ]
    if loads:
        latest = loads[0]
        stale = await session.scalar(
            select(func.count())
            .select_from(BoardLastRead)
            .join(Board, Board.id == BoardLastRead.board_id)
            .where(
                BoardLastRead.user_id == principal.user_id,
                Board.graph_id == graph.id,
                BoardLastRead.read_at < latest.finished_at,
            )
        )
        if stale:
            found.append(
                HomeChange(
                    kind="stale_boards",
                    title=f"{stale} board{'s' if stale != 1 else ''} read before the latest load",
                    detail=latest.source,
                    graph=graph.name,
                    at=latest.finished_at,  # type: ignore[arg-type]
                )
            )
    published = await session.execute(
        select(ModelVersion, Model.name)
        .join(Model, Model.id == ModelVersion.model_id)
        .where(Model.graph_id == graph.id, ModelVersion.published_at > since)
        .order_by(ModelVersion.published_at.desc())
        .limit(LIMIT)
    )
    found += [
        HomeChange(
            kind="published",
            title=f"{name} v{version.number} published",
            detail=version.note,
            graph=graph.name,
            at=version.published_at,  # type: ignore[arg-type]
        )
        for version, name in published
    ]
    return found


async def home(session: AsyncSession, principal: Principal) -> HomeOut:
    """Everything Home shows ``principal``."""
    places = list(
        await session.execute(
            select(UserPlace, Graph)
            .join(Graph, Graph.id == UserPlace.graph_id)
            .where(UserPlace.user_id == principal.user_id)
            .order_by(UserPlace.visited_at.desc())
        )
    )
    usable: dict[uuid.UUID, set[uuid.UUID | None] | None] = {}
    for _, graph in places:
        usable[graph.id] = await usable_world_ids(session, graph, principal)
    open_places = [(row, graph) for row, graph in places if usable[graph.id] is None or usable[graph.id]]

    graphs: list[HomeGraph] = []
    changed: list[HomeChange] = []
    for row, graph in open_places[:LIMIT]:
        connection = await session.get(Connection, graph.connection_id)
        last_read = await session.scalar(
            select(func.max(BoardLastRead.read_at))
            .join(Board, Board.id == BoardLastRead.board_id)
            .where(BoardLastRead.user_id == principal.user_id, Board.graph_id == graph.id)
        )
        graphs.append(
            HomeGraph(
                name=graph.name,
                connection_kind=connection.kind if connection else "",
                place=await place_out(session, graph, principal, row),
                reachable=connection.last_check_ok if connection else None,
                last_read_at=last_read,
            )
        )
    for row, graph in open_places:
        if row.since is not None:
            changed += await _changed(session, principal, graph, row.since)

    boards: list[HomeBoard] = []
    reads = await session.execute(
        select(BoardLastRead, Board, Graph)
        .join(Board, Board.id == BoardLastRead.board_id)
        .join(Graph, Graph.id == Board.graph_id)
        .where(BoardLastRead.user_id == principal.user_id)
        .order_by(BoardLastRead.read_at.desc())
    )
    for read, board, graph in reads:
        if graph.id not in usable:
            usable[graph.id] = await usable_world_ids(session, graph, principal)
        if usable[graph.id] is not None and read.world_id not in usable[graph.id]:  # type: ignore[operator]
            continue
        world = await session.get(World, read.world_id) if read.world_id else None
        boards.append(
            HomeBoard(id=board.id, title=board.title, graph=graph.name, world=world_ref(world), read_at=read.read_at)
        )
        if len(boards) == LIMIT:
            break

    drafts: list[HomeDraft] = []
    if principal.can_model and open_places:
        found = await session.execute(
            select(ModelVersion, Model.name, Graph.name)
            .join(Model, Model.id == ModelVersion.model_id)
            .join(Graph, Graph.id == Model.graph_id)
            .where(
                ModelVersion.state == VersionState.DRAFT,
                Graph.id.in_([graph.id for _, graph in open_places]),
            )
            .order_by(ModelVersion.edited_at.desc().nulls_last())
            .limit(LIMIT)
        )
        drafts = [
            HomeDraft(graph=g, model=m, number=v.number, changes=v.changes, edited_at=v.edited_at) for v, m, g in found
        ]

    return HomeOut(
        continue_=HomeContinue(graph=graphs[0].name, place=graphs[0].place) if graphs else None,
        graphs=graphs,
        boards=boards,
        drafts=drafts,
        changed=sorted(changed, key=lambda c: c.at, reverse=True)[:LIMIT],
        returning=bool(places),
    )
