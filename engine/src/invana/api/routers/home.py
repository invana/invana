"""The caller's place in a Graph, and their Home.

Studio puts a place each time a page of a Graph opens and reads it back to open the
Graph there again; Home is one read of everything the engine composes for it. Both
are the caller's own.
"""

from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep
from invana.backend.graphs.graphs import get_graph
from invana.backend.home.home import HomeOut, home
from invana.backend.home.places import PlaceIn, PlaceOut, get_place, put_place
from invana.backend.home.preview import PreviewIn, PreviewOut, preview
from invana.backend.home.search import SearchKind, SearchOut, pin, search
from invana.backend.home.setup import SetupOut, me_setup, setup_for

router = APIRouter(tags=["home"])


class PinIn(BaseModel):
    """A recent item to pin or unpin."""

    graph: str
    item: str
    pinned: bool


@router.put("/api/graphs/{graph}/place", status_code=status.HTTP_204_NO_CONTENT)
async def put(graph: str, body: PlaceIn, principal: CurrentPrincipal, database: DatabaseDep) -> Response:
    """Keep the caller's place in the Graph; its refs must be the Graph's and its World one the caller may use."""
    async with database.session() as session:
        await put_place(session, await get_graph(session, graph, principal.user_id), principal, body)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/graphs/{graph}/place")
async def place(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> PlaceOut | None:
    """The caller's place in the Graph, with its label; null before the first put."""
    async with database.session() as session:
        return await get_place(session, await get_graph(session, graph, principal.user_id), principal)


@router.get("/api/me/home")
async def me_home(principal: CurrentPrincipal, database: DatabaseDep) -> HomeOut:
    """Everything Home shows the caller."""
    async with database.session() as session:
        return await home(session, principal)


@router.get("/api/me/setup")
async def me_setup_route(principal: CurrentPrincipal, database: DatabaseDep) -> SetupOut:
    """How far the caller's Graph is along its four first steps; all undone, with no Graph, when there is none."""
    async with database.session() as session:
        return await me_setup(session, principal)


@router.get("/api/graphs/{graph}/setup")
async def graph_setup(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> SetupOut:
    """How far one Graph is along its four first steps."""
    async with database.session() as session:
        found = await get_graph(session, graph, principal.user_id)
        return await setup_for(session, found)


@router.get("/api/me/search")
async def me_search(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    q: str = "",
    kind: SearchKind | None = None,
    graph: str | None = None,
) -> SearchOut:
    """The caller's recent work, or what matches ``q``; ``graph`` is the one open, ranked first and suggested for."""
    async with database.session() as session:
        found = await get_graph(session, graph, principal.user_id) if graph else None
        return await search(session, principal, q=q, kind=kind, graph=found)


@router.put("/api/me/recents/pin", status_code=status.HTTP_204_NO_CONTENT)
async def me_pin(body: PinIn, principal: CurrentPrincipal, database: DatabaseDep) -> Response:
    """Pin or unpin one of the caller's recent items; up to ten are pinned."""
    async with database.session() as session:
        await pin(session, principal, await get_graph(session, body.graph, principal.user_id), body.item, body.pinned)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/graphs/{graph}/preview")
async def graph_preview(
    graph: str, item: Annotated[PreviewIn, Query()], principal: CurrentPrincipal, database: DatabaseDep
) -> PreviewOut:
    """The facts of one item in the Graph, for search's preview; read from the engine, never the graph database."""
    async with database.session() as session:
        return await preview(session, principal, await get_graph(session, graph, principal.user_id), item)
