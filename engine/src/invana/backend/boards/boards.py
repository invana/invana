"""Boards: list, create, get, patch, delete, and remove a panel.

A board is its owner's: anyone else asking for it gets ``board.not_found``. Every
write checks the caller may use the board's World and checks the spec, so a refused
one changes nothing::

    board = await create_board(session, graph, principal, title="Hubs", world=None, spec=spec)
    patched = await patch_board(session, graph, principal, board.id, [AddOp(op="add", panel=panel)])
    await remove_panel(session, graph, principal, board.id, "hubs-table")
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.boards.models import Board, BoardOut, BoardPatched, BoardSummary, WorldRef
from invana.backend.boards.spec import (
    AddOp,
    BoardSpec,
    ChangeOp,
    RemoveOp,
    apply_patch,
    board_invalid,
    check_spec,
)
from invana.backend.boards.story import Step, Story, check_story
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.scope.access import require_world
from invana.backend.ontology.scope.world import DEFAULT_WORLD, World, get_world


class BoardNotFound(NotFound):
    """No board by that id is the caller's on this Graph."""

    code = "board.not_found"
    title = "Board not found"


class StoryNotFound(NotFound):
    """The board has no story."""

    code = "story.not_found"
    title = "Story not found"


async def named_world(session: AsyncSession, graph: Graph, name: str | None) -> World | None:
    """The World named ``name``; ``None`` (the default World) for no name or ``default``."""
    return None if name in (None, DEFAULT_WORLD) else await get_world(session, graph, name)  # type: ignore[arg-type]


def world_ref(world: World | None) -> WorldRef:
    """``world`` by id and name."""
    return WorldRef(id=world.id, name=world.name) if world else WorldRef(id=None, name=DEFAULT_WORLD)


async def board_world(session: AsyncSession, board: Board) -> World | None:
    """The World ``board`` reads in."""
    return await session.get(World, board.world_id) if board.world_id else None


async def own_board(session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID) -> Board:
    """``board_id`` if it is ``principal``'s on ``graph``, else ``BoardNotFound``."""
    board = await session.get(Board, board_id)
    if board is None or board.graph_id != graph.id or board.owner_id != principal.user_id:
        raise BoardNotFound(f"{graph.name} has no board {board_id} of yours.")
    return board


async def board_out(session: AsyncSession, board: Board) -> BoardOut:
    """``board`` as the API answers it."""
    return BoardOut(
        id=board.id,
        title=board.title,
        world=world_ref(await board_world(session, board)),
        spec=BoardSpec.model_validate(board.spec),
        spec_version=board.spec_version,
        created_at=board.created_at,
        updated_at=board.updated_at,
    )


async def list_boards(
    session: AsyncSession, graph: Graph, principal: Principal, *, world: str | None = None
) -> list[BoardSummary]:
    """``principal``'s boards on ``graph``, latest first; ``world`` keeps one World's."""
    query = select(Board).where(Board.graph_id == graph.id, Board.owner_id == principal.user_id)
    if world is not None:
        w = await named_world(session, graph, world)
        query = query.where(Board.world_id == w.id if w else Board.world_id.is_(None))
    out = []
    for board in await session.scalars(query.order_by(Board.updated_at.desc())):
        out.append(
            BoardSummary(
                id=board.id,
                title=board.title,
                world=world_ref(await board_world(session, board)),
                panels=len(BoardSpec.model_validate(board.spec).panels()),
                updated_at=board.updated_at,
            )
        )
    return out


async def create_board(
    session: AsyncSession, graph: Graph, principal: Principal, *, title: str, world: str | None, spec: BoardSpec
) -> BoardOut:
    """A new board of ``principal``'s in ``world``, its spec checked first."""
    w = await named_world(session, graph, world)
    await require_world(session, graph, w, principal)
    issues = await check_spec(session, graph, principal, w, spec)
    if issues:
        raise board_invalid(issues)
    board = Board(
        graph_id=graph.id,
        owner_id=principal.user_id,
        world_id=w.id if w else None,
        title=title.strip() or "Untitled board",
        spec=spec.model_dump(mode="json"),
    )
    session.add(board)
    await session.flush()
    await session.refresh(board)
    return await board_out(session, board)


async def get_board(session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID) -> BoardOut:
    """One of ``principal``'s boards."""
    return await board_out(session, await own_board(session, graph, principal, board_id))


async def patch_board(
    session: AsyncSession,
    graph: Graph,
    principal: Principal,
    board_id: uuid.UUID,
    ops: list[AddOp | ChangeOp | RemoveOp],
) -> BoardPatched:
    """Apply ``ops`` to the board, all or nothing; only the added and changed panels' plans are validated again."""
    board = await own_board(session, graph, principal, board_id)
    world = await board_world(session, board)
    await require_world(session, graph, world, principal)
    patched = apply_patch(BoardSpec.model_validate(board.spec), ops)
    issues = patched.issues + await check_spec(session, graph, principal, world, patched.spec, plans=patched.touched)
    if board.story:  # a story is held to the board: a patch may not leave a step without its panel
        issues += check_story(Story.model_validate(board.story), patched.spec)
    if issues:
        raise board_invalid(issues)
    board.spec = patched.spec.model_dump(mode="json")
    await session.flush()
    await session.refresh(board)
    return BoardPatched(
        board=await board_out(session, board),
        added=patched.added,
        changed=patched.changed,
        removed=patched.removed,
    )


async def remove_panel(
    session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID, panel: str
) -> BoardOut:
    """The board without ``panel``; its last panel is not removed (``board.empty``): delete the board instead."""
    return (await patch_board(session, graph, principal, board_id, [RemoveOp(op="remove", panel=panel)])).board


async def delete_board(session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID) -> None:
    """Delete one of ``principal``'s boards."""
    await session.delete(await own_board(session, graph, principal, board_id))
    await session.flush()


async def tell_story(
    session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID, *, title: str, steps: list[Step]
) -> Story:
    """The board's story, replaced by ``steps``, checked first; a refused one leaves the story as it was."""
    board = await own_board(session, graph, principal, board_id)
    await require_world(session, graph, await board_world(session, board), principal)
    story = Story(title=title.strip(), steps=steps)
    issues = check_story(story, BoardSpec.model_validate(board.spec))
    if issues:
        raise board_invalid(issues)
    board.story = story.model_dump(mode="json", exclude_none=True)
    await session.flush()
    return story


async def get_story(session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID) -> Story:
    """The board's story, or ``StoryNotFound``."""
    board = await own_board(session, graph, principal, board_id)
    if not board.story:
        raise StoryNotFound(f"{board.title} has no story.")
    return Story.model_validate(board.story)


async def clear_story(session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID) -> None:
    """The board without its story."""
    board = await own_board(session, graph, principal, board_id)
    board.story = None
    await session.flush()
