"""Places: where each person last was in each Graph, so the Graph opens there again.

Studio puts a place each time a page of a Graph opens; there is one row per person
and Graph. A put more than 30 minutes after the last starts a visit, and ``since``
keeps when the visit before ended, which is what Home's "changed since" reads. A
place's refs are ids, so a rename keeps it; a deleted one reads as the section
above it. The engine composes its label from today's names::

    await put_place(session, graph, principal, PlaceIn(area=Area.EXPLORE, section=Section.BOARD, board=board.id))
    place = await get_place(session, graph, principal)   # PlaceOut(label="Explore › Hubs", ...) or None

Each put also remembers what was opened, one row per person, Graph and item
(``user_recents``), which search opens on; the 50 newest unpinned are kept.
"""

# ruff: noqa: RUF001, RUF002, RUF003 — labels are joined with ›, as Studio's breadcrumb is

import uuid
from datetime import datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel
from sqlalchemy import Enum, ForeignKey, case, delete, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import Index

from invana.backend.access.identity.models import Principal
from invana.backend.boards.boards import named_world, own_board, world_ref
from invana.backend.boards.models import Board, WorldRef
from invana.backend.core.db import Base, utcnow
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphdata.loads import Load, get_load
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import EdgeType, Model, ModelVersion, NodeType, VersionState
from invana.backend.ontology.models.store import get_model
from invana.backend.ontology.scope.world import World

VISIT_GAP = timedelta(minutes=30)
KEEP_RECENT = 50  # unpinned recent items kept per person
RECENT_COLUMNS = {  # a ref a section needs, and the column that holds it
    "board": "board_id",
    "model": "model_id",
    "type": "type_key",
    "record": "record_key",
    "load": "load_id",
    "world": "world_id",
}


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class Area(StrEnum):
    """The product a place is in."""

    EXPLORE = "explore"
    MODEL = "model"


class Section(StrEnum):
    """One Studio page of an area."""

    EXPLORE = "explore"  # Explore's index
    BOARD = "board"
    GLOBAL_MODEL = "global_model"  # Model's index
    DATABASE = "database"
    USAGE = "usage"  # Health › Usage
    PERFORMANCE = "performance"  # Health › Performance
    GUARDRAILS = "guardrails"
    MODEL = "model"
    TYPE = "type"
    RECORDS = "records"
    TYPE_RECORDS = "type_records"  # one type's records
    RECORD = "record"
    LOADS = "loads"
    LOAD = "load"
    WORLD = "world"


EXPLORE_SECTIONS = {Section.EXPLORE, Section.BOARD}

NEEDS: dict[Section, tuple[str, ...]] = {
    Section.BOARD: ("board",),
    Section.MODEL: ("model",),
    Section.TYPE: ("model", "type"),
    Section.TYPE_RECORDS: ("model", "type"),
    Section.RECORD: ("model", "type", "record"),
    Section.LOAD: ("load",),
    Section.WORLD: ("world",),
}

ABOVE: dict[Section, Section] = {  # where a place reads when a ref it needs is gone
    Section.BOARD: Section.EXPLORE,
    Section.MODEL: Section.GLOBAL_MODEL,
    Section.TYPE: Section.MODEL,
    Section.TYPE_RECORDS: Section.RECORDS,
    Section.RECORD: Section.TYPE_RECORDS,
    Section.LOAD: Section.LOADS,
}


class PlaceInvalid(ValidationFailed):
    """A place whose section is of another area, or lacks a ref it needs."""

    code = "place.invalid"
    title = "Place invalid"


class UserPlace(Base):
    """A person's last place in a Graph."""

    __tablename__ = "user_places"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), primary_key=True)
    area: Mapped[Area] = mapped_column(_enum(Area, "place_area"))
    section: Mapped[Section] = mapped_column(_enum(Section, "place_section"))
    board_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("boards.id", ondelete="SET NULL"))
    model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ontology_models.id", ondelete="SET NULL"))
    type_key: Mapped[uuid.UUID | None]  # the type's lineage key
    record_key: Mapped[str | None]  # the record's key value as text
    load_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("loads.id", ondelete="SET NULL"))
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"))  # null: default
    visited_at: Mapped[datetime]  # the last put
    since: Mapped[datetime | None]  # the end of the visit before this one; null on the first


class UserRecent(Base):
    """One thing a person opened in a Graph: a place, kept per item rather than per Graph."""

    __tablename__ = "user_recents"
    __table_args__ = (Index("ix_user_recents_user_id_opened_at", "user_id", text("opened_at DESC")),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), primary_key=True)
    item: Mapped[str] = mapped_column(primary_key=True)  # the section and the ids it needs: "board:<id>"
    area: Mapped[Area] = mapped_column(_enum(Area, "place_area"))
    section: Mapped[Section] = mapped_column(_enum(Section, "place_section"))
    board_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("boards.id", ondelete="SET NULL"))
    model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ontology_models.id", ondelete="SET NULL"))
    type_key: Mapped[uuid.UUID | None]  # the type's lineage key
    record_key: Mapped[str | None]  # the record's key value as text
    load_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("loads.id", ondelete="SET NULL"))
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"))  # last used
    pinned: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    opened_at: Mapped[datetime]  # the last put of this item


class PlaceIn(BaseModel):
    """A place to put: models, types and Worlds by name (a type also by key), boards and loads by id."""

    area: Area
    section: Section
    board: uuid.UUID | None = None
    model: str | None = None
    type: str | None = None
    record: str | None = None
    load: uuid.UUID | None = None
    world: str | None = None  # the World in use, or the world page's; none: the default World


class TypeRef(BaseModel):
    """A type by lineage key and today's name."""

    key: uuid.UUID
    name: str


class PlaceRef(BaseModel):
    """A place as it reads today, with its label: what Studio opens."""

    area: Area
    section: Section
    board: uuid.UUID | None
    model: str | None
    type: TypeRef | None
    record: str | None
    load: uuid.UUID | None
    world: WorldRef
    label: str  # the area and the page's crumbs: "Explore › Hubs"


class PlaceOut(PlaceRef):
    """A person's place in a Graph, and when they were there."""

    visited_at: datetime
    since: datetime | None


async def _types(session: AsyncSession, model: Model) -> list[tuple[uuid.UUID, str]]:
    """The node and edge types of ``model``'s active version, then its draft's, by key and name."""
    found: list[tuple[uuid.UUID, str]] = []
    for row in (NodeType, EdgeType):
        query = (
            select(row.key, row.name, ModelVersion.state)
            .join(ModelVersion, ModelVersion.id == row.version_id)
            .where(ModelVersion.model_id == model.id, ModelVersion.state.in_([VersionState.ACTIVE, VersionState.DRAFT]))
        )
        found += [(k, n) for k, n, _ in sorted(await session.execute(query), key=lambda r: r[2] != "active")]
    return found


async def _type_key(session: AsyncSession, model: Model, ref: str) -> uuid.UUID:
    """The key of ``model``'s type named, or keyed, ``ref``; ``NotFound`` when it has none."""
    for key, name in await _types(session, model):
        if ref in (name, str(key)):
            return key
    raise NotFound(f"{model.name} has no type {ref!r}.")


async def put_place(session: AsyncSession, graph: Graph, principal: Principal, data: PlaceIn) -> None:
    """Keep ``data`` as ``principal``'s place in ``graph``; a put after a 30-minute gap starts a visit."""
    if (data.section in EXPLORE_SECTIONS) != (data.area == Area.EXPLORE):
        raise PlaceInvalid(f"{data.section.value!r} is not a section of {data.area.value}.")
    needs = NEEDS.get(data.section, ())
    missing = [ref for ref in needs if not getattr(data, ref)]
    if missing:
        raise PlaceInvalid(f"The {data.section.value} section needs {', '.join(missing)}.")
    board = await own_board(session, graph, principal, data.board) if "board" in needs and data.board else None
    model = await get_model(session, graph, data.model) if "model" in needs and data.model else None
    type_key = await _type_key(session, model, data.type) if model and "type" in needs and data.type else None
    load = await get_load(session, graph, data.load) if "load" in needs and data.load else None
    world = await named_world(session, graph, data.world)
    now = utcnow()
    values = {
        "area": data.area,
        "section": data.section,
        "board_id": board.id if board else None,
        "model_id": model.id if model else None,
        "type_key": type_key,
        "record_key": data.record if "record" in needs else None,
        "load_id": load.id if load else None,
        "world_id": world.id if world else None,
        "visited_at": now,
    }
    put = insert(UserPlace).values(user_id=principal.user_id, graph_id=graph.id, since=None, **values)
    gap = put.excluded.visited_at - UserPlace.visited_at > VISIT_GAP
    await session.execute(
        put.on_conflict_do_update(
            index_elements=[UserPlace.user_id, UserPlace.graph_id],
            set_={**values, "since": case((gap, UserPlace.visited_at), else_=UserPlace.since)},
        )
    )
    await _remember(session, graph, principal, values)


def recent_item(section: Section, ids: dict[str, object]) -> str:
    """What a recent is keyed by: the section and the ids it needs, ``type:<model id>:<type key>``.

    ``ids`` holds the row's columns (``board_id``, ``type_key``…); a World page with no World is the default's.
    """
    columns = [RECENT_COLUMNS[ref] for ref in NEEDS.get(section, ())]
    return ":".join([section.value, *(str(ids.get(column) or "default") for column in columns)])


async def _remember(session: AsyncSession, graph: Graph, principal: Principal, values: dict[str, object]) -> None:
    """Upsert the item of the place just put, then drop the person's unpinned items past ``KEEP_RECENT``."""
    opened = values["visited_at"]
    columns = {k: v for k, v in values.items() if k != "visited_at"}
    item = recent_item(values["section"], values)  # type: ignore[arg-type]
    put = insert(UserRecent).values(
        user_id=principal.user_id, graph_id=graph.id, item=item, pinned=False, opened_at=opened, **columns
    )
    await session.execute(
        put.on_conflict_do_update(
            index_elements=[UserRecent.user_id, UserRecent.graph_id, UserRecent.item],
            set_={**columns, "opened_at": opened},
        )
    )
    mine = (UserRecent.user_id == principal.user_id, UserRecent.pinned.is_(False))
    kept = select(UserRecent.graph_id, UserRecent.item).where(*mine).order_by(UserRecent.opened_at.desc())
    await session.execute(
        delete(UserRecent).where(
            *mine, tuple_(UserRecent.graph_id, UserRecent.item).not_in(kept.limit(KEEP_RECENT).scalar_subquery())
        )
    )


async def place_ref(session: AsyncSession, row: UserPlace | UserRecent) -> PlaceRef:
    """``row`` as it reads today: gone refs fall to the section above, an ungranted World to the default."""
    board = await session.get(Board, row.board_id) if row.board_id else None
    model = await session.get(Model, row.model_id) if row.model_id else None
    names = dict(await _types(session, model)) if model else {}
    type_ = TypeRef(key=row.type_key, name=names[row.type_key]) if row.type_key in names else None
    load = await session.get(Load, row.load_id) if row.load_id else None
    world = await session.get(World, row.world_id) if row.world_id else None
    held = {"board": board, "model": model, "type": type_, "record": row.record_key, "load": load, "world": True}
    section = row.section
    while section in ABOVE and not all(held[ref] for ref in NEEDS[section]):
        section = ABOVE[section]
    uses = NEEDS.get(section, ())
    crumbs = {
        Section.EXPLORE: [],
        Section.BOARD: [board.title if board else ""],
        Section.GLOBAL_MODEL: ["Global model"],
        Section.DATABASE: ["Database"],
        Section.USAGE: ["Usage"],
        Section.PERFORMANCE: ["Performance"],
        Section.GUARDRAILS: ["Guardrails"],
        Section.MODEL: [model.name if model else ""],
        Section.TYPE: [model.name if model else "", type_.name if type_ else ""],
        Section.RECORDS: ["Records"],
        Section.TYPE_RECORDS: ["Records", model.name if model else "", type_.name if type_ else ""],
        Section.RECORD: ["Records", model.name if model else "", type_.name if type_ else "", row.record_key or ""],
        Section.LOADS: ["Loads"],
        Section.LOAD: ["Loads", load.source if load else ""],
        Section.WORLD: ["Worlds", world_ref(world).name],
    }[section]
    return PlaceRef(
        area=row.area,
        section=section,
        board=board.id if board and "board" in uses else None,
        model=model.name if model and "model" in uses else None,
        type=type_ if "type" in uses else None,
        record=row.record_key if "record" in uses else None,
        load=load.id if load and "load" in uses else None,
        world=world_ref(world),
        label=" › ".join([row.area.value.capitalize(), *crumbs]),
    )


async def place_out(session: AsyncSession, graph: Graph, principal: Principal, row: UserPlace) -> PlaceOut:
    """``row`` as it reads today, with when the person was there."""
    ref = await place_ref(session, row)
    return PlaceOut(**ref.model_dump(), visited_at=row.visited_at, since=row.since)


async def get_place(session: AsyncSession, graph: Graph, principal: Principal) -> PlaceOut | None:
    """``principal``'s place in ``graph`` as it reads today, or ``None`` before the first put."""
    row = await session.get(UserPlace, (principal.user_id, graph.id))
    return await place_out(session, graph, principal, row) if row else None
