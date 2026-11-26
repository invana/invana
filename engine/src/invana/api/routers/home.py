"""The caller's place in a Graph, and their Home.

Studio puts a place each time a page of a Graph opens and reads it back to open the
Graph there again; Home is one read of everything the engine composes for it. Both
are the caller's own.
"""

from fastapi import APIRouter, Response, status

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep
from invana.backend.graphs.graphs import get_graph
from invana.backend.home.home import HomeOut, home
from invana.backend.home.places import PlaceIn, PlaceOut, get_place, put_place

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
