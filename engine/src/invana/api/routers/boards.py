"""Explore's boards: list, create, get, read, fork, delete a board and remove a panel.

Every route is the caller's own boards; another's is ``board.not_found``. A spec the
check refuses is 422 with every issue; a World the caller may not use is
``world.denied``. Reading runs every source in the board's World, each recorded.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, status
from pydantic import BaseModel

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep, require_graph_connector
from invana.backend.access.record.recorder import AccessAction
from invana.backend.boards.boards import (
    clear_story,
    create_board,
    delete_board,
    fork_board,
    get_board,
    get_story,
    list_boards,
    remove_panel,
    rename_board,
    tell_story,
)
from invana.backend.boards.models import BoardIn, BoardOut, BoardRead, BoardSummary
from invana.backend.boards.provenance import Provenance, get_provenance
from invana.backend.boards.read import read_board
from invana.backend.boards.story import Step, Story
from invana.backend.graphs.graphs import get_graph

router = APIRouter(prefix="/api/graphs/{graph}/boards", tags=["boards"])


@router.get("")
async def boards(
    graph: str, principal: CurrentPrincipal, database: DatabaseDep, world: str | None = None
) -> list[BoardSummary]:
    """The caller's boards on the Graph, latest first; ``world`` keeps one World's."""
    async with database.session() as session:
        return await list_boards(session, await get_graph(session, graph, principal.user_id), principal, world=world)


@router.post("", status_code=status.HTTP_201_CREATED)
async def new_board(graph: str, body: BoardIn, principal: CurrentPrincipal, database: DatabaseDep) -> BoardOut:
    """A new board, its spec checked; a draw from the left is one."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await create_board(session, g, principal, title=body.title, world=body.world, spec=body.spec)


@router.get("/{board}")
async def board(graph: str, board: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> BoardOut:
    """One of the caller's boards."""
    async with database.session() as session:
        return await get_board(session, await get_graph(session, graph, principal.user_id), principal, board)


class RenameIn(BaseModel):
    """A board's new title."""

    title: str


@router.patch("/{board}")
async def rename(
    graph: str, board: uuid.UUID, body: RenameIn, principal: CurrentPrincipal, database: DatabaseDep
) -> BoardOut:
    """Retitle one of the caller's boards; a blank title is refused."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await rename_board(session, g, principal, board, title=body.title)


class ForkIn(BaseModel):
    """Where to fork from: a settled turn of the board's conversation; left out, its last."""

    turn: int | None = None


@router.post("/{board}/fork", status_code=status.HTTP_201_CREATED)
async def fork(
    graph: str, board: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep, body: ForkIn | None = None
) -> BoardOut:
    """A new board as the board stood after ``turn``, on a session that carries on from its conversation there."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await fork_board(session, g, principal, board, turn=body.turn if body else None)


@router.post("/{board}/read")
async def read(
    graph: str,
    board: uuid.UUID,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
    world: str | None = None,
    panel: Annotated[list[str] | None, Query()] = None,
) -> BoardRead:
    """Read every source, each recorded; ``world`` reads in another World; a repeated ``panel`` reads only those."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        connector = await require_graph_connector(request, session, g, principal)
        done = await read_board(session, g, connector, principal, board, world=world, panels=panel)
    await recorder.record(
        AccessAction.BOARD_READ,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={
            "board": str(board),
            "world": done.world.name,
            "panels": [{"panel": p.panel, "status": p.status, "run_id": p.run_id} for p in done.panels],
        },
    )
    return done


@router.get("/{board}/provenance")
async def provenance(graph: str, board: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> Provenance:
    """Made by: the board's conversation, its LLM, the tools that ran, and its reads."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await get_provenance(session, g, principal, board)


class StoryIn(BaseModel):
    """A story to tell: its title and steps."""

    title: str = ""
    steps: list[Step]


@router.get("/{board}/story")
async def story(graph: str, board: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> Story:
    """The board's story; ``story.not_found`` when none is told."""
    async with database.session() as session:
        return await get_story(session, await get_graph(session, graph, principal.user_id), principal, board)


@router.put("/{board}/story")
async def put_story(
    graph: str, board: uuid.UUID, body: StoryIn, principal: CurrentPrincipal, database: DatabaseDep
) -> Story:
    """Tell the board's story, replacing any; every issue refuses it whole."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await tell_story(session, g, principal, board, title=body.title, steps=body.steps)


@router.delete("/{board}/story", status_code=status.HTTP_204_NO_CONTENT)
async def drop_story(graph: str, board: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> Response:
    """Clear the board's story."""
    async with database.session() as session:
        await clear_story(session, await get_graph(session, graph, principal.user_id), principal, board)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{board}", status_code=status.HTTP_204_NO_CONTENT)
async def drop_board(graph: str, board: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> Response:
    """Delete one of the caller's boards."""
    async with database.session() as session:
        await delete_board(session, await get_graph(session, graph, principal.user_id), principal, board)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{board}/panels/{panel}")
async def drop_panel(
    graph: str, board: uuid.UUID, panel: str, principal: CurrentPrincipal, database: DatabaseDep
) -> BoardOut:
    """The board without ``panel``; its last panel is refused as ``board.empty``."""
    async with database.session() as session:
        return await remove_panel(session, await get_graph(session, graph, principal.user_id), principal, board, panel)
