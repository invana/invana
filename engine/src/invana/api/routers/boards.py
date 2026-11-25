"""Explore's boards: list, create, get, read, delete a board and remove a panel.

Every route is the caller's own boards; another's is ``board.not_found``. A spec the
check refuses is 422 with every issue; a World the caller may not use is
``world.denied``. Reading runs every source in the board's World, each recorded.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, status

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep, require_graph_connector
from invana.backend.boards.boards import create_board, delete_board, get_board, list_boards, remove_panel
from invana.backend.boards.models import BoardIn, BoardOut, BoardRead, BoardSummary
from invana.backend.boards.read import read_board
from invana.backend.graphs.graphs import get_graph

router = APIRouter(prefix="/api/graphs/{graph}/boards", tags=["boards"])


@router.get("")
async def boards(
    graph: str, principal: CurrentPrincipal, database: DatabaseDep, world: str | None = None
) -> list[BoardSummary]:
    """The caller's boards on the Graph, latest first; ``world`` keeps one World's."""
    async with database.session() as session:
        return await list_boards(session, await get_graph(session, graph), principal, world=world)


@router.post("", status_code=status.HTTP_201_CREATED)
async def new_board(graph: str, body: BoardIn, principal: CurrentPrincipal, database: DatabaseDep) -> BoardOut:
    """A new board, its spec checked; a draw from the left is one."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await create_board(session, g, principal, title=body.title, world=body.world, spec=body.spec)


@router.get("/{board}")
async def board(graph: str, board: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> BoardOut:
    """One of the caller's boards."""
    async with database.session() as session:
        return await get_board(session, await get_graph(session, graph), principal, board)


@router.post("/{board}/read")
async def read(
    graph: str,
    board: uuid.UUID,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    world: str | None = None,
    panel: Annotated[list[str] | None, Query()] = None,
) -> BoardRead:
    """Read every source, each recorded; ``world`` reads in another World; a repeated ``panel`` reads only those."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        connector = await require_graph_connector(request, session, g, principal)
        return await read_board(session, g, connector, principal, board, world=world, panels=panel)


@router.delete("/{board}", status_code=status.HTTP_204_NO_CONTENT)
async def drop_board(graph: str, board: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> Response:
    """Delete one of the caller's boards."""
    async with database.session() as session:
        await delete_board(session, await get_graph(session, graph), principal, board)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{board}/panels/{panel}")
async def drop_panel(
    graph: str, board: uuid.UUID, panel: str, principal: CurrentPrincipal, database: DatabaseDep
) -> BoardOut:
    """The board without ``panel``; its last panel is refused as ``board.empty``."""
    async with database.session() as session:
        return await remove_panel(session, await get_graph(session, graph), principal, board, panel)
