"""Boards: list, create, get, patch, rename, fork, delete, and remove a panel.

A board is its owner's: anyone else asking for it gets ``board.not_found``. Every
write checks the caller may use the board's World and checks the spec, so a refused
one changes nothing::

    board = await create_board(session, graph, principal, title="Hubs", world=None, spec=spec)
    patched = await patch_board(session, graph, principal, board.id, [AddOp(op="add", panel=panel)])
    await remove_panel(session, graph, principal, board.id, "hubs-table")
    fork = await fork_board(session, graph, principal, board.id, turn=2)  # the board as it stood after turn 2
"""

import uuid
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.boards.models import (
    Board,
    BoardLastRead,
    BoardOut,
    BoardPatched,
    BoardSummary,
    BoardVersion,
    WorldRef,
)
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
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.scope.world import DEFAULT_WORLD, World, get_world


class BoardNotFound(NotFound):
    """No board by that id is the caller's on this Graph."""

    code = "board.not_found"
    title = "Board not found"


class ForkTurnInvalid(ValidationFailed):
    """The turn to fork from is not a settled turn of the board's conversation, or the board has none."""

    code = "board.fork_turn"
    title = "No such turn to fork from"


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
        session_id=board.session_id,
        created_at=board.created_at,
        updated_at=board.updated_at,
    )


async def list_boards(
    session: AsyncSession, graph: Graph, principal: Principal, *, world: str | None = None
) -> list[BoardSummary]:
    """``principal``'s boards on ``graph``, latest changed first, each with its story flag and the caller's last read.

    ``world`` keeps one World's.
    """
    query = select(Board).where(Board.graph_id == graph.id, Board.owner_id == principal.user_id)
    if world is not None:
        w = await named_world(session, graph, world)
        query = query.where(Board.world_id == w.id if w else Board.world_id.is_(None))
    reads = dict(
        (
            await session.execute(
                select(BoardLastRead.board_id, BoardLastRead.read_at).where(BoardLastRead.user_id == principal.user_id)
            )
        ).all()
    )
    out = []
    for board in await session.scalars(query.order_by(Board.updated_at.desc())):
        out.append(
            BoardSummary(
                id=board.id,
                title=board.title,
                world=world_ref(await board_world(session, board)),
                panels=len(BoardSpec.model_validate(board.spec).panels()),
                has_story=board.story is not None,
                updated_at=board.updated_at,
                read_at=reads.get(board.id),
            )
        )
    return out


async def create_board(
    session: AsyncSession, graph: Graph, principal: Principal, *, title: str, world: str | None, spec: BoardSpec
) -> BoardOut:
    """A new board of ``principal``'s in ``world``, its spec checked first."""
    w = await named_world(session, graph, world)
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
    await keep_version(session, board)
    await session.refresh(board)
    return await board_out(session, board)


async def fork_board(
    session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID, *, turn: int | None = None
) -> BoardOut:
    """A new board of ``principal``'s, and a session that carries on from the board's at ``turn``.

    Nothing of the conversation is copied: the new session points at the board's (``forked_from``) and reads its
    turns up to ``turn`` (``forked_at_turn``), any settled turn it reads, its own or inherited; left out, the last
    settled one. The new board's spec is the board as it stood after that turn. A board with no conversation forks
    as a board alone, from its spec now.
    """
    from invana.backend.ai.sessions import (  # noqa: PLC0415 - the assistant imports boards
        Session,
        TurnState,
        conversation,
    )

    board = await own_board(session, graph, principal, board_id)
    fork = Board(
        graph_id=graph.id,
        owner_id=principal.user_id,
        world_id=board.world_id,
        title=f"{board.title} · fork",
        spec=board.spec,
    )
    if board.session_id is None and turn is not None:
        raise ForkTurnInvalid(f"Board {board_id} has no conversation, so it forks from its spec now, not a turn.")
    if board.session_id is not None:
        parent = await session.get(Session, board.session_id)
        settled = [t.n for t in await conversation(session, parent) if t.state is not TurnState.RUNNING]
        if turn is not None and turn not in settled:
            raise ForkTurnInvalid(f"Turn {turn} is not a settled turn of this board's conversation.")
        at = turn if turn is not None else max(settled, default=parent.forked_at_turn or 0)
        fork.spec = await spec_at(session, parent, at) or board.spec
        carried = Session(
            user_id=parent.user_id,
            graph_id=parent.graph_id,
            connection_id=parent.connection_id,
            llm=parent.llm,
            title=parent.title,
            forked_from=parent.id,
            forked_at_turn=at,
        )
        session.add(carried)
        await session.flush()
        fork.session_id = carried.id
    session.add(fork)
    await session.flush()
    await keep_version(session, fork)
    await session.refresh(fork)
    return await board_out(session, fork)


async def keep_version(session: AsyncSession, board: Board) -> None:
    """Write the board's spec as a version, unless it is the same as the last one."""
    last = await session.scalar(
        select(BoardVersion.spec)
        .where(BoardVersion.board_id == board.id)
        .order_by(BoardVersion.created_at.desc())
        .limit(1)
    )
    if last != board.spec:
        session.add(BoardVersion(board_id=board.id, spec=board.spec))
        await session.flush()


async def spec_at(session: AsyncSession, conversation_row: Any, n: int) -> dict[str, Any] | None:
    """The spec of the conversation's board as it stood after turn ``n``; none when no version says.

    A turn the conversation inherited is read from the board it was forked from, up the chain; a board gone from
    that chain gives this board's earliest version.
    """
    from invana.backend.ai.sessions import Session, Turn  # noqa: PLC0415 - the assistant imports boards

    row = conversation_row
    own = await session.scalar(select(Board.id).where(Board.session_id == row.id))
    versions = select(BoardVersion.spec).where(BoardVersion.board_id == own)
    if row.forked_from is not None and row.forked_at_turn is not None and n <= row.forked_at_turn:
        parent = await session.get(Session, row.forked_from)
        found = await spec_at(session, parent, n) if parent is not None else None
        if found is not None or own is None:
            return found
        return await session.scalar(versions.order_by(BoardVersion.created_at).limit(1))
    if own is None:
        return None
    after = await session.scalar(select(Turn.created_at).where(Turn.session_id == row.id, Turn.n == n + 1))
    if after is not None:
        versions = versions.where(BoardVersion.created_at < after)
    return await session.scalar(versions.order_by(BoardVersion.created_at.desc()).limit(1))


async def link_session(
    session: AsyncSession, principal: Principal, graph: Graph, board_id: uuid.UUID, session_id: uuid.UUID
) -> bool:
    """Make ``session_id`` the conversation of the person's board, when the board has none and the session has no board.

    A board has one conversation and a conversation one board, so a second board in a session stays without one.
    """
    taken = select(Board.id).where(Board.session_id == session_id).exists()
    done = await session.execute(
        update(Board)
        .where(
            Board.id == board_id,
            Board.graph_id == graph.id,
            Board.owner_id == principal.user_id,
            Board.session_id.is_(None),
            ~taken,
        )
        .values(session_id=session_id)
    )
    return done.rowcount == 1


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
    patched = apply_patch(BoardSpec.model_validate(board.spec), ops)
    issues = patched.issues + await check_spec(session, graph, principal, world, patched.spec, plans=patched.touched)
    if board.story:  # a story is held to the board: a patch may not leave a step without its panel
        issues += check_story(Story.model_validate(board.story), patched.spec)
    if issues:
        raise board_invalid(issues)
    board.spec = patched.spec.model_dump(mode="json")
    await session.flush()
    await keep_version(session, board)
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


async def rename_board(
    session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID, *, title: str
) -> BoardOut:
    """The board retitled; a blank title is refused."""
    board = await own_board(session, graph, principal, board_id)
    if not title.strip():
        raise ValidationFailed("A board needs a title.")
    board.title = title.strip()
    await session.flush()
    await session.refresh(board)
    return await board_out(session, board)


async def prune_versions(session: AsyncSession) -> int:
    """Keep only the versions a fork can take: per board, the last between two turns of its session.

    A board with no session keeps its newest. Answers how many went.
    """
    done = await session.execute(
        text(
            """
            DELETE FROM board_versions v USING boards b
            WHERE v.board_id = b.id AND EXISTS (
                SELECT 1 FROM board_versions w
                WHERE w.board_id = v.board_id AND w.created_at > v.created_at AND NOT EXISTS (
                    SELECT 1 FROM assistant_turns t
                    WHERE t.session_id = b.session_id AND t.created_at > v.created_at AND t.created_at <= w.created_at
                )
            )
            """
        )
    )
    return int(done.rowcount or 0)


async def delete_board(session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID) -> None:
    """Delete one of ``principal``'s boards."""
    await session.delete(await own_board(session, graph, principal, board_id))
    await session.flush()


async def tell_story(
    session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID, *, title: str, steps: list[Step]
) -> Story:
    """The board's story, replaced by ``steps``, checked first; a refused one leaves the story as it was."""
    board = await own_board(session, graph, principal, board_id)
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
