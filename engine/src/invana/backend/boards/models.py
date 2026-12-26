"""Boards: a saved layout of panels on one Graph, in one World, owned by its maker.

A board stores its spec, never a value; opening it reads every source again
(``read.py``), which stamps the reader's ``BoardLastRead``. The shapes the API
answers live here too::

    board = Board(graph_id=graph.id, owner_id=principal.user_id, world_id=None, title="Hubs", spec=spec)
    last = await session.get(BoardLastRead, (principal.user_id, board.id))  # when they last read it, and in which World
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import ForeignKey, Index, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.boards.spec import SPEC_VERSION, BoardSpec
from invana.backend.boards.story import STORY_VERSION
from invana.backend.core.db import Base, HasId, HasTimestamps
from invana.backend.ontology.models.base import Geo
from invana.backend.ontology.queryplan.aggregate import AggregateRow
from invana.backend.ontology.scope.scope import PlanEdge, PlanNode


class Board(HasId, HasTimestamps, Base):
    """A board: its title, its World and its spec."""

    __tablename__ = "boards"
    __table_args__ = (Index("ix_boards_graph_id_owner_id", "graph_id", "owner_id"),)

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"))
    owner_id: Mapped[uuid.UUID]  # who made it
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"))  # null: default
    title: Mapped[str]
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the BoardSpec
    spec_version: Mapped[int] = mapped_column(default=SPEC_VERSION)  # the BoardSpec format
    story: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the Story; null until told
    story_version: Mapped[int] = mapped_column(default=STORY_VERSION)  # the Story format
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assistant_sessions.id", ondelete="RESTRICT"), unique=True
    )  # the conversation that made it; null for a board drawn by hand until its first question


class BoardVersion(HasId, Base):
    """The board's spec as it was after one change, so a fork at an earlier turn takes the board as it stood then."""

    __tablename__ = "board_versions"

    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), index=True)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the BoardSpec as it was
    created_at: Mapped[datetime] = mapped_column(
        server_default=func.clock_timestamp()
    )  # when the change was made; the clock, not the transaction's start


class BoardLastRead(Base):
    """A person's last read of a board, stamped by the engine when the read settles."""

    __tablename__ = "board_reads"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    board_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), primary_key=True)
    read_at: Mapped[datetime]  # the last read
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"))  # null: default


class WorldRef(BaseModel):
    """A World by id and name; the default World has no id."""

    id: uuid.UUID | None
    name: str


class BoardIn(BaseModel):
    """A new board: its title, the World it reads in (the default World when none), and its spec."""

    title: str
    world: str | None = None
    spec: BoardSpec


class BoardOut(BaseModel):
    """A board as saved."""

    id: uuid.UUID
    title: str
    world: WorldRef
    spec: BoardSpec
    spec_version: int
    session_id: uuid.UUID | None  # its conversation; null until its first question
    created_at: datetime
    updated_at: datetime


class BoardSummary(BaseModel):
    """A board in a list."""

    id: uuid.UUID
    title: str
    world: WorldRef
    panels: int
    has_story: bool
    updated_at: datetime
    read_at: datetime | None  # the caller's last read; null if never read


class BoardPatched(BaseModel):
    """A board after a patch, and the panels it added, changed and removed."""

    board: BoardOut
    added: list[str]
    changed: list[str]
    removed: list[str]


class PanelIssue(BaseModel):
    """Why a panel did not fill."""

    code: str
    message: str


class RefRead(BaseModel):
    """A narrative reference, resolved by the engine from the panel's read."""

    ref: str  # as written: panel#n.measure
    panel: str
    value: float | int | str | None  # the measure, or the group's name for ``.group``
    group: Any  # the row's group
    status: Literal["ok", "missing", "refused"]  # missing: the row is not there; refused: the panel did not read


class PanelRead(BaseModel):
    """One panel's source, read."""

    panel: str
    status: Literal["ok", "refused", "failed"]
    world: WorldRef
    read_at: datetime  # when the database answered, or refused
    took_ms: float
    run_id: str | None  # the run it was recorded as
    deprecated: list[str] = []  # the deprecated types and properties it read
    nodes: list[PlanNode] = []
    edges: list[PlanEdge] = []
    rows: list[AggregateRow] = []  # an aggregate's
    groups: int | None = None  # an aggregate's groups before its limit
    refs: list[RefRead] = []  # a narrative's
    geo: dict[str, Geo] = {}  # a map's: each node type it answers, by Model.type, and the properties that place it
    unplaced: int | None = None  # a map's nodes with no place by their type's geo
    issue: PanelIssue | None = None


class LitRead(BaseModel):
    """The records a step lights: the ids at the positions asked, and how many positions the read no longer holds."""

    panel: str
    ids: list[str]  # a node's id, or an aggregate row's group
    missing: int


class StepRead(BaseModel):
    """A story's step, resolved from the read."""

    step: str
    refs: list[RefRead]  # the caption's references
    lit: LitRead | None  # none when the step has no focus
    status: Literal["ok", "gone"]  # gone: focus was asked and none of it is there, or the panel did not read


class StoryRead(BaseModel):
    """A board's story, resolved from one read."""

    title: str
    steps: list[StepRead]


class BoardRead(BaseModel):
    """A board's sources, read in one World."""

    board: uuid.UUID
    world: WorldRef
    read_at: datetime  # the oldest panel's
    stale_at: datetime  # read_at plus 15 minutes
    panels: list[PanelRead]
    story: StoryRead | None = None  # when the whole board is read and has a story
    map_basemap: str | None = None  # when the board has a map: themed, none, or a MapLibre style URL
