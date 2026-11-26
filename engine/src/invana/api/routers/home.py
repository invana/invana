"""The caller's place in a Graph, and their Home.

Studio puts a place each time a page of a Graph opens and reads it back to open the
Graph there again; Home is one read of everything the engine composes for it. Both
are the caller's own.
"""

from fastapi import APIRouter, Response, status

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import get_graph
from invana.backend.home.home import HomeOut, home
from invana.backend.home.places import PlaceIn, PlaceOut, get_place, put_place
from invana.backend.home.setup import SetupOut, me_setup, setup_for
from invana.backend.ontology.scope.access import usable_world_ids

router = APIRouter(tags=["home"])


@router.put("/api/graphs/{graph}/place", status_code=status.HTTP_204_NO_CONTENT)
async def put(graph: str, body: PlaceIn, principal: CurrentPrincipal, database: DatabaseDep) -> Response:
    """Keep the caller's place in the Graph; its refs must be the Graph's and its World one the caller may use."""
    async with database.session() as session:
        await put_place(session, await get_graph(session, graph), principal, body)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/graphs/{graph}/place")
async def place(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> PlaceOut | None:
    """The caller's place in the Graph, with its label; null before the first put."""
    async with database.session() as session:
        return await get_place(session, await get_graph(session, graph), principal)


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
        found = await get_graph(session, graph)
        if (usable := await usable_world_ids(session, found, principal)) is not None and not usable:
            raise NotFound(f"No Graph named {graph!r}.")
        return await setup_for(session, found)
