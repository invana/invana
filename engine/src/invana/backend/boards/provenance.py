"""Made by: what made a board: its conversation, its LLM, the tools that ran, and who read it since::

made = await get_provenance(session, graph, principal, board_id)
made.turns[0].question, made.turns[0].tools   # what was asked; the tools that answered it
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal, User
from invana.backend.access.record.recorder import AccessAction, AccessEvent
from invana.backend.ai.sessions import Session, Turn, inherited
from invana.backend.boards.boards import own_board
from invana.backend.graphs.graphs import Graph


class ToolMade(BaseModel):
    """One tool the LLM ran."""

    name: str
    outcome: str
    writes: bool
    rows: int
    took_ms: float


class TurnMade(BaseModel):
    """One question and the tools that answered it; the question is empty once the conversation's text is cleared."""

    session_id: uuid.UUID  # the session it belongs to: a fork's parent for a turn the fork reads from there
    n: int
    question: str
    tools: list[ToolMade]


class ReadOf(BaseModel):
    """A time the board was read: who, in which World, and each panel's run."""

    at: datetime
    by: str | None
    world: str | None
    panels: list[dict[str, Any]]


class Provenance(BaseModel):
    """A board's provenance; ``session_id`` is null for a board no question has touched."""

    board: uuid.UUID
    session_id: uuid.UUID | None
    forked_from: uuid.UUID | None  # the session its conversation carries on from; null when not a fork
    llm: str | None
    cleared: bool  # the conversation's text has been cleared; its rows remain
    turns: list[TurnMade]  # a fork's inherited turns first, each naming its own session
    reads: list[ReadOf]


@dataclass
class Conversation:
    """A conversation as the log keeps it: its LLM and its turns."""

    llm: str | None
    cleared: bool  # the text has been cleared; the rows remain
    turns: list[TurnMade]


def turn_made(t: Turn) -> TurnMade:
    """``t`` as provenance shows it: the question and each tool's outcome, never its arguments."""
    return TurnMade(
        session_id=t.session_id,
        n=t.n,
        question=t.question,
        tools=[
            ToolMade(
                name=s["name"],
                outcome=s.get("outcome", ""),
                writes=bool(s.get("writes")),
                rows=int(s.get("rows") or 0),
                took_ms=float(s.get("took_ms") or 0),
            )
            for s in t.tools
        ],
    )


async def conversation_of(session: AsyncSession, session_id: uuid.UUID) -> Conversation:
    """What session ``session_id`` asked and which tools ran."""
    row = await session.get(Session, session_id)
    turns = list(await session.scalars(select(Turn).where(Turn.session_id == session_id).order_by(Turn.n)))
    return Conversation(
        llm=row.llm if row else None,
        cleared=bool(turns) and all(t.question == "" for t in turns),
        turns=[turn_made(t) for t in turns],
    )


async def get_provenance(session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID) -> Provenance:
    """The person's board's provenance."""
    board = await own_board(session, graph, principal, board_id)
    reads = await _reads(session, board.id)
    if board.session_id is None:
        return Provenance(
            board=board.id, session_id=None, forked_from=None, llm=None, cleared=False, turns=[], reads=reads
        )
    made = await conversation_of(session, board.session_id)
    row = await session.get(Session, board.session_id)
    above = [turn_made(t) for t in await inherited(session, row)] if row else []
    return Provenance(
        board=board.id,
        session_id=board.session_id,
        forked_from=row.forked_from if row else None,
        llm=made.llm,
        cleared=made.cleared,
        turns=[*above, *made.turns],
        reads=reads,
    )


async def _reads(session: AsyncSession, board_id: uuid.UUID) -> list[ReadOf]:
    rows = await session.execute(
        select(AccessEvent, User.username)
        .outerjoin(User, User.id == AccessEvent.user_id)
        .where(AccessEvent.action == AccessAction.BOARD_READ, AccessEvent.detail["board"].astext == str(board_id))
        .order_by(AccessEvent.id.desc())
        .limit(50)
    )
    return [
        ReadOf(at=e.occurred_at, by=name, world=e.detail.get("world"), panels=e.detail.get("panels", []))
        for e, name in rows
    ]
