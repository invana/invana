"""Recent and search: the caller's recent work, or what matches what they typed.

Everything is the caller's own: their Graphs and what is on them. An empty query
answers what they opened (``user_recents``, written with each place), what they
pinned, and what waits for them in the open Graph; a query matches names anywhere,
ignoring case, ranks them and counts every kind, so each filter can show its number::

    out = await search(session, principal, q="", graph=graph)   # out.recent, out.pinned, out.suggested
    out = await search(session, principal, q="port")            # out.results, out.counts["type"]
    await pin(session, principal, graph, item="board:<id>", pinned=True)

A result opens as a place (``PlaceRef``), the same shape Studio already maps to its routes.
"""

# ruff: noqa: RUF001, RUF003 — labels are joined with ›, as Studio's breadcrumb is

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import Select, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.boards.models import Board
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphdata.loads import Load, LoadState
from invana.backend.graphs.graphs import Graph
from invana.backend.home.places import (
    Area,
    PlaceRef,
    Section,
    UserPlace,
    UserRecent,
    place_out,
    place_ref,
    recent_item,
)
from invana.backend.ontology.icons import TypeIcon
from invana.backend.ontology.models.base import EdgeType, Model, ModelVersion, NodeType, VersionState
from invana.backend.ontology.scope.world import World

LIMIT = 50  # results, and unpinned recent items, in one answer
PIN_LIMIT = 10


class SearchKind(StrEnum):
    """What an item is."""

    GRAPH = "graph"
    MODEL = "model"
    TYPE = "type"  # a node or an edge type
    PROPERTY = "property"
    BOARD = "board"
    LOAD = "load"
    WORLD = "world"
    RECORD = "record"  # a recent only: a record's page
    VIEW = "view"  # a recent only: a page that is not a thing, History or Performance


KIND_OF_SECTION = {
    Section.BOARD: SearchKind.BOARD,
    Section.MODEL: SearchKind.MODEL,
    Section.TYPE: SearchKind.TYPE,
    Section.RECORD: SearchKind.RECORD,
    Section.LOAD: SearchKind.LOAD,
    Section.WORLD: SearchKind.WORLD,
}

SEARCHED = [k for k in SearchKind if k not in (SearchKind.RECORD, SearchKind.VIEW)]


class SearchItem(BaseModel):
    """One thing to open: a recent item or a result."""

    item: str | None  # the recent's key; null for a result never opened
    kind: SearchKind
    graph: str
    name: str
    detail: str  # where it is: "airways › Model › AirRoutes"
    place: PlaceRef | None  # null: a Graph never opened, which opens in Explore
    pinned: bool
    opened_at: datetime | None
    icon: str | None = None  # a node type's icon; null for any other item and for a type with none


class SearchSuggestion(BaseModel):
    """Something waiting in the open Graph."""

    kind: Literal["draft", "load_failed", "upload_data", "new_graph"]
    graph: str
    title: str  # the model's name, the load's source, "Upload data" or "New Graph"
    changes: int | None  # a draft's changes against the active version
    at: datetime | None  # a draft's last edit, or when the load failed
    place: PlaceRef | None  # null for new_graph: Studio opens New Graph


class SearchOut(BaseModel):
    """The answer: recent work for an empty query, ranked results and counts for a typed one."""

    pinned: list[SearchItem]
    recent: list[SearchItem]
    suggested: list[SearchSuggestion]
    results: list[SearchItem]
    counts: dict[SearchKind, int]


class RecentPinLimit(ValidationFailed):
    """A pin past ``PIN_LIMIT``."""

    code = "recent.pin_limit"
    title = "Too many pinned"


@dataclass
class _Row:
    """A place that was never put: what a result opens, read like a stored one."""

    area: Area
    section: Section
    board_id: uuid.UUID | None = None
    model_id: uuid.UUID | None = None
    type_key: uuid.UUID | None = None
    record_key: str | None = None
    load_id: uuid.UUID | None = None
    world_id: uuid.UUID | None = None


@dataclass
class _Match:
    kind: SearchKind
    graph: Graph
    name: str
    detail: str
    row: _Row | None  # null: a Graph, which opens at the caller's place in it


def _name_and_detail(graph: str, label: str) -> tuple[str, str]:
    """A recent's name is the label's last crumb; the rest, after the Graph, says where it is."""
    *where, name = label.split(" › ")
    return name, " › ".join([graph, *where])


IconKey = tuple[uuid.UUID, uuid.UUID]  # (model id, type key)


def _icon_key(row: UserRecent | _Row | None) -> IconKey | None:
    """The type a type's item names, by its model and lineage key; ``None`` for any other item."""
    if row is None or row.section != Section.TYPE or row.model_id is None or row.type_key is None:
        return None
    return row.model_id, row.type_key


async def _icons(session: AsyncSession, keys: Iterable[IconKey | None]) -> dict[IconKey, str]:
    """The icons set on the types ``keys`` name, in one query."""
    wanted = {k for k in keys if k is not None}
    if not wanted:
        return {}
    rows = await session.scalars(select(TypeIcon).where(tuple_(TypeIcon.model_id, TypeIcon.type_key).in_(wanted)))
    return {(r.model_id, r.type_key): r.icon for r in rows}


async def _item(session: AsyncSession, graph: Graph, row: UserRecent, icons: dict[IconKey, str]) -> SearchItem | None:
    """``row`` as an item; ``None`` when its own ref is gone and it reads as the page above."""
    ref = await place_ref(session, row)
    if ref.section != row.section:
        return None
    name, detail = _name_and_detail(graph.name, ref.label)
    return SearchItem(
        item=row.item,
        kind=KIND_OF_SECTION.get(row.section, SearchKind.VIEW),
        graph=graph.name,
        name=name,
        detail=detail,
        place=ref,
        pinned=row.pinned,
        opened_at=row.opened_at,
        icon=icons.get(key) if (key := _icon_key(row)) else None,
    )


async def _recents(session: AsyncSession, principal: Principal) -> tuple[list[SearchItem], list[SearchItem]]:
    """The caller's pinned items and up to ``LIMIT`` unpinned ones, newest first."""
    rows = await session.execute(
        select(UserRecent, Graph)
        .join(Graph, Graph.id == UserRecent.graph_id)
        .where(UserRecent.user_id == principal.user_id, Graph.owner_id == principal.user_id)
        .order_by(UserRecent.opened_at.desc())
    )
    found = list(rows.tuples())
    icons = await _icons(session, (_icon_key(row) for row, _ in found))
    pinned: list[SearchItem] = []
    recent: list[SearchItem] = []
    for row, graph in found:
        item = await _item(session, graph, row, icons)
        if item is None:
            continue
        if row.pinned:
            pinned.append(item)
        elif len(recent) < LIMIT:
            recent.append(item)
    return pinned, recent


async def _suggested(session: AsyncSession, principal: Principal, graph: Graph) -> list[SearchSuggestion]:
    """The drafts open in ``graph``, its loads failed since the caller's visit before this one, then Upload data
    (a published model, no load yet) and New Graph, always last."""
    found: list[SearchSuggestion] = []
    drafts = await session.execute(
        select(ModelVersion, Model)
        .join(Model, Model.id == ModelVersion.model_id)
        .where(Model.graph_id == graph.id, ModelVersion.state == VersionState.DRAFT)
        .order_by(ModelVersion.edited_at.desc().nulls_last())
    )
    for version, model in drafts:
        place = await place_ref(session, _Row(Area.MODEL, Section.MODEL, model_id=model.id))
        found.append(
            SearchSuggestion(
                kind="draft",
                graph=graph.name,
                title=model.name,
                changes=version.changes,
                at=version.edited_at,
                place=place,
            )
        )
    since = await session.scalar(
        select(UserPlace.since).where(UserPlace.user_id == principal.user_id, UserPlace.graph_id == graph.id)
    )
    if since is not None:
        loads = await session.scalars(
            select(Load)
            .where(Load.graph_id == graph.id, Load.state == LoadState.FAILED, Load.finished_at > since)
            .order_by(Load.finished_at.desc())
        )
        for load in loads:
            place = await place_ref(session, _Row(Area.MODEL, Section.LOAD, load_id=load.id))
            found.append(
                SearchSuggestion(
                    kind="load_failed",
                    graph=graph.name,
                    title=load.source,
                    changes=None,
                    at=load.finished_at,
                    place=place,
                )
            )
    published = await session.scalar(
        select(func.count())
        .select_from(ModelVersion)
        .join(Model, Model.id == ModelVersion.model_id)
        .where(Model.graph_id == graph.id, ModelVersion.published_at.is_not(None))
    )
    loaded = await session.scalar(select(func.count()).select_from(Load).where(Load.graph_id == graph.id))
    if published and not loaded:
        place = await place_ref(session, _Row(Area.MODEL, Section.LOADS))
        found.append(
            SearchSuggestion(
                kind="upload_data", graph=graph.name, title="Upload data", changes=None, at=None, place=place
            )
        )
    found.append(
        SearchSuggestion(kind="new_graph", graph=graph.name, title="New Graph", changes=None, at=None, place=None)
    )
    return found


def _like(q: str) -> str:
    """``q`` anywhere, with ``%``, ``_`` and the escape taken literally."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _mine(query: Select, principal: Principal) -> Select:
    return query.where(Graph.owner_id == principal.user_id)


TypeFound = tuple[str, NodeType | EdgeType, Model, Graph]  # its kind's label, the type, its model and Graph


async def _types(session: AsyncSession, principal: Principal) -> Iterable[TypeFound]:
    """Every node and edge type of the caller's models, the active version's first, each lineage once."""
    seen: set[tuple[uuid.UUID, uuid.UUID]] = set()
    found = []
    for row, kind in ((NodeType, "Node type"), (EdgeType, "Edge type")):
        query = (
            select(row, Model, Graph, ModelVersion.state)
            .join(ModelVersion, ModelVersion.id == row.version_id)
            .join(Model, Model.id == ModelVersion.model_id)
            .join(Graph, Graph.id == Model.graph_id)
            .where(ModelVersion.state.in_([VersionState.ACTIVE, VersionState.DRAFT]))
        )
        rows = sorted(await session.execute(_mine(query, principal)), key=lambda r: r[3] != VersionState.ACTIVE)
        for type_, model, graph, _ in rows:
            if (model.id, type_.key) not in seen:
                seen.add((model.id, type_.key))
                found.append((kind, type_, model, graph))
    return found


async def _matches(session: AsyncSession, principal: Principal, q: str, kinds: list[SearchKind]) -> list[_Match]:
    """Everything of ``kinds`` whose name holds ``q``, ignoring case."""
    like = _like(q)
    needle = q.lower()
    found: list[_Match] = []
    if SearchKind.GRAPH in kinds:
        graphs = await session.scalars(_mine(select(Graph), principal).where(Graph.name.ilike(like)))
        found += [_Match(SearchKind.GRAPH, g, g.name, "Graph", None) for g in graphs]
    if SearchKind.MODEL in kinds:
        rows = await session.execute(
            _mine(select(Model, Graph).join(Graph, Graph.id == Model.graph_id), principal).where(Model.name.ilike(like))
        )
        found += [
            _Match(SearchKind.MODEL, g, m.name, f"{g.name} › Model", _Row(Area.MODEL, Section.MODEL, model_id=m.id))
            for m, g in rows
        ]
    if SearchKind.TYPE in kinds or SearchKind.PROPERTY in kinds:
        for label, type_, model, graph in await _types(session, principal):
            row = _Row(Area.MODEL, Section.TYPE, model_id=model.id, type_key=type_.key)
            if SearchKind.TYPE in kinds and needle in type_.name.lower():
                found.append(_Match(SearchKind.TYPE, graph, type_.name, f"{graph.name} › {model.name} · {label}", row))
            if SearchKind.PROPERTY in kinds:
                for prop in type_.properties:
                    if needle in prop["name"].lower():
                        name = f"{type_.name}.{prop['name']}"
                        found.append(_Match(SearchKind.PROPERTY, graph, name, f"{graph.name} › {model.name}", row))
    if SearchKind.BOARD in kinds:
        rows = await session.execute(
            _mine(select(Board, Graph).join(Graph, Graph.id == Board.graph_id), principal).where(
                Board.owner_id == principal.user_id, Board.title.ilike(like)
            )
        )
        found += [
            _Match(
                SearchKind.BOARD, g, b.title, f"{g.name} › Explore", _Row(Area.EXPLORE, Section.BOARD, board_id=b.id)
            )
            for b, g in rows
        ]
    if SearchKind.LOAD in kinds:
        rows = await session.execute(
            _mine(select(Load, Graph).join(Graph, Graph.id == Load.graph_id), principal).where(Load.source.ilike(like))
        )
        found += [
            _Match(SearchKind.LOAD, g, ld.source, f"{g.name} › Loads", _Row(Area.MODEL, Section.LOAD, load_id=ld.id))
            for ld, g in rows
        ]
    if SearchKind.WORLD in kinds:
        rows = await session.execute(
            _mine(select(World, Graph).join(Graph, Graph.id == World.graph_id), principal).where(World.name.ilike(like))
        )
        found += [
            _Match(SearchKind.WORLD, g, w.name, f"{g.name} › Worlds", _Row(Area.MODEL, Section.WORLD, world_id=w.id))
            for w, g in rows
        ]
    return found


def _bucket(name: str, q: str) -> int:
    """0 the whole name, 1 its start, 2 a word's start, 3 anywhere."""
    name, q = name.lower(), q.lower()
    if name == q:
        return 0
    if name.startswith(q):
        return 1
    return 2 if re.search(r"(^|[\s_.\-·›])" + re.escape(q), name) else 3


async def _results(
    session: AsyncSession, principal: Principal, q: str, kind: SearchKind | None, graph: Graph | None
) -> tuple[list[SearchItem], dict[SearchKind, int]]:
    """Up to ``LIMIT`` matches of ``kind`` (every kind when none), ranked, and every kind's count."""
    matches = await _matches(session, principal, q, SEARCHED)
    counts = dict.fromkeys(SEARCHED, 0)
    for match in matches:
        counts[match.kind] += 1
    shown = [m for m in matches if kind is None or m.kind == kind]
    recents = {
        (row.graph_id, row.item): row
        for row in await session.scalars(select(UserRecent).where(UserRecent.user_id == principal.user_id))
    }
    places = {
        row.graph_id: row
        for row in await session.scalars(select(UserPlace).where(UserPlace.user_id == principal.user_id))
    }

    def recent(match: _Match) -> UserRecent | None:
        if match.row is None:
            return None
        return recents.get((match.graph.id, recent_item(match.row.section, vars(match.row))))

    def rank(match: _Match) -> tuple[int, float, bool, str]:
        opened = recent(match)
        if match.row is None and match.graph.id in places:
            at = places[match.graph.id].visited_at
        else:
            at = opened.opened_at if opened else None
        return (
            _bucket(match.name, q),
            -(at.timestamp() if at else 0),
            graph is None or match.graph.id != graph.id,
            match.name.lower(),
        )

    ranked = sorted(shown, key=rank)[:LIMIT]
    icons = await _icons(session, (_icon_key(m.row) for m in ranked))
    results: list[SearchItem] = []
    for match in ranked:
        opened = recent(match)
        if match.row is None:
            here = places.get(match.graph.id)
            place = await place_out(session, match.graph, principal, here) if here else None
        else:
            place = await place_ref(session, match.row)
        results.append(
            SearchItem(
                item=opened.item if opened else None,
                kind=match.kind,
                graph=match.graph.name,
                name=match.name,
                detail=match.detail,
                place=place,
                pinned=bool(opened and opened.pinned),
                opened_at=opened.opened_at if opened else None,
                icon=icons.get(key) if (key := _icon_key(match.row)) else None,
            )
        )
    return results, counts


async def search(
    session: AsyncSession,
    principal: Principal,
    q: str = "",
    kind: SearchKind | None = None,
    graph: Graph | None = None,
) -> SearchOut:
    """The caller's recent work for an empty ``q`` (every item of ``kind`` when one is given), else what matches."""
    q = q.strip()
    if not q and kind is None:
        pinned, recent = await _recents(session, principal)
        suggested = await _suggested(session, principal, graph) if graph else []
        return SearchOut(pinned=pinned, recent=recent, suggested=suggested, results=[], counts={})
    results, counts = await _results(session, principal, q, kind, graph)
    return SearchOut(pinned=[], recent=[], suggested=[], results=results, counts=counts)


async def pin(session: AsyncSession, principal: Principal, graph: Graph, item: str, pinned: bool) -> None:
    """Pin or unpin one of the caller's recent items; ``NotFound`` for one never opened."""
    row = await session.get(UserRecent, (principal.user_id, graph.id, item))
    if row is None:
        raise NotFound(f"Nothing opened as {item!r} in {graph.name}.")
    if pinned and not row.pinned:
        count = await session.scalar(
            select(func.count())
            .select_from(UserRecent)
            .where(UserRecent.user_id == principal.user_id, UserRecent.pinned.is_(True))
        )
        if (count or 0) >= PIN_LIMIT:
            raise RecentPinLimit(f"Up to {PIN_LIMIT} items can be pinned; unpin one first.")
    row.pinned = pinned
