"""Preview: the facts of the one item search has highlighted.

Read from what the engine holds, never from the graph database, so a highlight
costs a few local reads. Each fact is a label and a value, or a time Studio words
("2 h ago"); a draft also lists its changes, one per line::

    out = await preview(session, principal, graph, PreviewIn(kind="type", model="Ports", type=port.key))
    out.facts   # [Fact(label="Model", value="Ports"), Fact(label="Key", value="code"), ...]

A ref the item does not reach (a deleted board, a type no version holds) is ``NotFound``.
"""

# ruff: noqa: RUF001 — an edge type's ends are joined with →, as the board draws them

import uuid
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal, User
from invana.backend.boards.boards import named_world, own_board, world_ref
from invana.backend.boards.models import Board, BoardLastRead
from invana.backend.boards.spec import BoardSpec
from invana.backend.connectors.connections import Connection
from invana.backend.core.db import utcnow
from invana.backend.core.errors import NotFound
from invana.backend.graphdata.loads import Load, LoadState, get_load
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, Model, ModelVersion, VersionState
from invana.backend.ontology.models.diff import describe_property, diff
from invana.backend.ontology.models.store import (
    active_version,
    actives,
    draft_version,
    get_model,
    list_models,
    version_content,
    version_view,
)
from invana.backend.ontology.queryplan.log import QueryRun
from invana.backend.ontology.scope.guardrails import Guardrail
from invana.backend.ontology.scope.world import World, WorldHiddenType, WorldModel
from invana.backend.ontology.stitches import Stitch, StitchState

PreviewKind = Literal["graph", "model", "type", "property", "board", "load", "world", "record", "draft", "view"]
LISTED = 5  # names listed in one fact before "+N"
RUNS_OVER = timedelta(days=7)


class PreviewIn(BaseModel):
    """What to preview: a kind and the refs of its place."""

    kind: PreviewKind
    section: str | None = None  # a view's page: guardrails, database, loads, usage, performance, records, …
    board: uuid.UUID | None = None
    model: str | None = None
    type: uuid.UUID | None = None  # the type's lineage key
    property: str | None = None
    record: str | None = None
    load: uuid.UUID | None = None
    world: str | None = None


class Fact(BaseModel):
    """One line of the preview: a value, or a time Studio words."""

    label: str
    value: str | None = None
    at: datetime | None = None


class PreviewOut(BaseModel):
    """The facts, then lines read one per line (a draft's changes)."""

    facts: list[Fact]
    lines: list[str] = []


def _names(names: list[str]) -> str:
    """Up to ``LISTED`` names, then how many more; "none" for none."""
    if not names:
        return "none"
    shown = ", ".join(names[:LISTED])
    return f"{shown} +{len(names) - LISTED}" if len(names) > LISTED else shown


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


async def _username(session: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    user = await session.get(User, user_id) if user_id else None
    return user.username if user else None


async def _last_load(session: AsyncSession, graph: Graph, type_key: uuid.UUID | None = None) -> Fact:
    query = select(Load).where(Load.graph_id == graph.id, Load.state != LoadState.DRAFT)
    if type_key is not None:
        query = query.where(Load.type_key == type_key)
    load = await session.scalar(query.order_by(Load.created_at.desc()).limit(1))
    label = "Last load into it" if type_key else "Last load"
    if load is None:
        return Fact(label=label, value="none")
    return Fact(label=label, value=f"{load.source} · {load.state.value}", at=load.finished_at or load.created_at)


async def _graph(session: AsyncSession, graph: Graph) -> PreviewOut:
    connection = await session.get(Connection, graph.connection_id)
    reached = {True: "reached", False: "not reached", None: "never checked"}[
        connection.last_check_ok if connection else None
    ]
    active = [content for _, content in await actives(session, graph)]
    stitches = await session.scalar(
        select(func.count()).select_from(Stitch).where(Stitch.graph_id == graph.id, Stitch.state == StitchState.ACTIVE)
    )
    drafts = await session.scalar(
        select(func.count())
        .select_from(ModelVersion)
        .join(Model, Model.id == ModelVersion.model_id)
        .where(Model.graph_id == graph.id, ModelVersion.state == VersionState.DRAFT)
    )
    return PreviewOut(
        facts=[
            Fact(label="Database", value=f"{connection.kind if connection else '?'} · {reached}"),
            Fact(label="Models", value=str(len(await list_models(session, graph)))),
            Fact(label="Node types", value=str(sum(len(c.node_types) for c in active))),
            Fact(label="Edge types", value=str(sum(len(c.edge_types) for c in active))),
            Fact(label="Stitches", value=str(stitches or 0)),
            Fact(label="Drafts open", value=str(drafts or 0)),
            await _last_load(session, graph),
        ]
    )


async def _model(session: AsyncSession, graph: Graph, model: Model) -> PreviewOut:
    active = await active_version(session, model)
    draft = await draft_version(session, model)
    content = await version_content(session, active) if active else Content()
    worlds = await session.scalars(
        select(World.name).join(WorldModel, WorldModel.world_id == World.id).where(WorldModel.model_id == model.id)
    )
    facts = [
        Fact(
            label="Active version",
            value=f"v{active.number}" if active else "none",
            at=active.published_at if active else None,
        ),
        Fact(label="Published by", value=await _username(session, active.published_by) if active else None),
        Fact(label="Node types", value=str(len(content.node_types))),
        Fact(label="Edge types", value=str(len(content.edge_types))),
        Fact(
            label="Draft",
            value=_count(draft.changes, "change") if draft else "none",
            at=draft.edited_at if draft else None,
        ),
        Fact(label="Worlds that see it", value=_names(sorted(worlds))),
    ]
    return PreviewOut(facts=[f for f in facts if f.value is not None])


async def _content(session: AsyncSession, model: Model) -> Content:
    """The version a type is read from: the active one, else the draft."""
    version = await active_version(session, model) or await draft_version(session, model)
    if version is None:
        raise NotFound(f"{model.name} has no version.")
    return await version_view(session, version)


async def _type(session: AsyncSession, graph: Graph, model: Model, key: uuid.UUID) -> PreviewOut:
    content = await _content(session, model)
    names = {t.key: t.name for t in content.node_types}
    node = next((t for t in content.node_types if t.key == key), None)
    edge = next((t for t in content.edge_types if t.key == key), None)
    if node is None and edge is None:
        raise NotFound(f"{model.name} has no type keyed {key}.")
    shape = node or edge
    properties = [p.name for p in shape.properties]  # type: ignore[union-attr]
    facts = [Fact(label="Model", value=model.name)]
    if node is not None:
        facts.append(Fact(label="Kind", value="Node type" + (" · abstract" if node.abstract else "")))
        key_property = next((p.name for p in node.properties if p.key), None)
        facts.append(Fact(label="Key", value=key_property or "none"))
        facts.append(Fact(label="Properties", value=f"{len(properties)} · {_names(properties)}"))
        facts.append(Fact(label="Out", value=_names([e.name for e in content.edge_types if e.source_key == key])))
        facts.append(Fact(label="In", value=_names([e.name for e in content.edge_types if e.target_key == key])))
        if node.extends:
            facts.append(Fact(label="Extends", value=names.get(node.extends, "?")))
    else:
        ends = f"{names.get(edge.source_key, '?')} → {names.get(edge.target_key, '?')}"  # type: ignore[union-attr]
        facts.append(Fact(label="Kind", value=f"Edge type · {ends}"))
        facts.append(Fact(label="Properties", value=f"{len(properties)} · {_names(properties)}"))
    facts.append(await _last_load(session, graph, key))
    return PreviewOut(facts=facts)


async def _property(session: AsyncSession, model: Model, key: uuid.UUID, name: str) -> PreviewOut:
    content = await _content(session, model)
    shape = next((t for t in [*content.node_types, *content.edge_types] if t.key == key), None)
    found = next((p for p in shape.properties if p.name == name), None) if shape else None
    if shape is None or found is None:
        raise NotFound(f"No property {name!r} on that type.")
    flags = [flag for flag in ("key", "required", "unique", "multivalued") if getattr(found, flag)]
    return PreviewOut(
        facts=[
            Fact(label="Type", value=f"{model.name} › {shape.name}"),
            Fact(label="Range", value=found.range.value),
            Fact(label="Flags", value=", ".join(flags) or "none"),
            Fact(label="Index", value=found.index.value),
        ],
        lines=[describe_property(found)],
    )


async def _board(session: AsyncSession, graph: Graph, principal: Principal, board_id: uuid.UUID) -> PreviewOut:
    board = await own_board(session, graph, principal, board_id)
    panels = BoardSpec.model_validate(board.spec).panels()
    kinds = list(dict.fromkeys(p.kind for p in panels))
    read = await session.get(BoardLastRead, (principal.user_id, board.id))
    world = await session.get(World, board.world_id) if board.world_id else None
    return PreviewOut(
        facts=[
            Fact(label="Panels", value=f"{len(panels)} · {_names(kinds)}"),
            Fact(label="World", value=world_ref(world).name),
            Fact(label="You read it", value=None if read else "never", at=read.read_at if read else None),
            Fact(label="Story", value="told" if board.story else "none"),
        ]
    )


async def _load(session: AsyncSession, graph: Graph, load_id: uuid.UUID) -> PreviewOut:
    load = await get_load(session, graph, load_id)
    facts = [
        Fact(label="State", value=load.state.value),
        Fact(label="Created", value=str(load.created)),
        Fact(label="Updated", value=str(load.updated)),
        Fact(label="Refused", value=str(load.refused)),
        Fact(label="Finished", value=None if load.finished_at else "not yet", at=load.finished_at),
        Fact(label="By", value=await _username(session, load.created_by) or "—"),
    ]
    return PreviewOut(facts=facts)


async def _world(session: AsyncSession, graph: Graph, name: str) -> PreviewOut:
    world = await named_world(session, graph, name)
    guardrails = await session.scalar(select(func.count()).select_from(Guardrail).where(Guardrail.graph_id == graph.id))
    if world is None:  # the default World sees every model and hides nothing
        models = [m.name for m in await list_models(session, graph)]
        return PreviewOut(
            facts=[
                Fact(label="Models", value=f"every model · {_names(models)}"),
                Fact(label="Hidden types", value="0"),
                Fact(label="Window", value="none"),
                Fact(label="Guardrails", value=str(guardrails or 0)),
            ]
        )
    models = await session.scalars(
        select(Model.name).join(WorldModel, WorldModel.model_id == Model.id).where(WorldModel.world_id == world.id)
    )
    hidden = await session.scalar(
        select(func.count()).select_from(WorldHiddenType).where(WorldHiddenType.world_id == world.id)
    )
    window = " – ".join(d.date().isoformat() if d else "…" for d in (world.window_from, world.window_to))
    return PreviewOut(
        facts=[
            Fact(label="Models", value=_names(sorted(models))),
            Fact(label="Hidden types", value=str(hidden or 0)),
            Fact(label="Window", value=window if world.window_from or world.window_to else "none"),
            Fact(label="Guardrails", value=str(guardrails or 0)),
        ]
    )


async def _draft(session: AsyncSession, model: Model) -> PreviewOut:
    draft = await draft_version(session, model)
    if draft is None:
        raise NotFound(f"{model.name} has no draft.")
    active = await active_version(session, model)
    changes = diff(await version_content(session, active) if active else None, await version_content(session, draft))
    marks = {"added": "+", "changed": "~", "removed": "−"}
    return PreviewOut(
        facts=[
            Fact(label="Model", value=model.name),
            Fact(label="Changes", value=str(len(changes))),
            Fact(label="Edited", value=None if draft.edited_at else "not yet", at=draft.edited_at),
        ],
        lines=[f"{marks[c.kind]} {c.target.replace('_', ' ')} {c.where}" for c in changes],
    )


async def _view(session: AsyncSession, graph: Graph, principal: Principal, section: str | None) -> PreviewOut:
    count = lambda query: session.scalar(select(func.count()).select_from(query))  # noqa: E731
    if section == "guardrails":
        n = await count(select(Guardrail.id).where(Guardrail.graph_id == graph.id).subquery())
        return PreviewOut(facts=[Fact(label="Guardrails", value=str(n or 0))])
    if section == "database":
        checked = Fact(label="Checked", value=None if graph.drift_checked_at else "never", at=graph.drift_checked_at)
        drift = "not checked" if graph.drift is None else _count(graph.drift, "finding")
        return PreviewOut(facts=[Fact(label="Drift", value=drift), checked])
    if section == "loads":
        facts = []
        for state in (LoadState.RUNNING, LoadState.FAILED):
            query = select(Load.id).where(Load.graph_id == graph.id, Load.state == state).subquery()
            facts.append(Fact(label=state.value.capitalize(), value=str(await count(query) or 0)))
        return PreviewOut(facts=[*facts, await _last_load(session, graph)])
    if section in ("usage", "performance"):
        since = utcnow() - RUNS_OVER
        query = select(QueryRun.id).where(QueryRun.graph_id == graph.id, QueryRun.created_at >= since).subquery()
        return PreviewOut(facts=[Fact(label="Runs, last 7 days", value=str(await count(query) or 0))])
    if section == "explore":
        query = select(Board.id).where(Board.graph_id == graph.id, Board.owner_id == principal.user_id).subquery()
        return PreviewOut(facts=[Fact(label="Your boards", value=str(await count(query) or 0))])
    active = [content for _, content in await actives(session, graph)]  # records, the global model, the rest
    return PreviewOut(
        facts=[
            Fact(label="Models", value=str(len(await list_models(session, graph)))),
            Fact(label="Node types", value=str(sum(len(c.node_types) for c in active))),
        ]
    )


async def _record(session: AsyncSession, model: Model, key: uuid.UUID, record: str | None) -> PreviewOut:
    content = await _content(session, model)
    shape = next((t for t in content.node_types if t.key == key), None)
    if shape is None:
        raise NotFound(f"{model.name} has no node type keyed {key}.")
    key_property = next((p.name for p in shape.properties if p.key), "key")
    facts = [
        Fact(label="Type", value=shape.name),
        Fact(label="Model", value=model.name),
        Fact(label=key_property, value=record or "?"),
    ]
    return PreviewOut(facts=facts)


async def preview(session: AsyncSession, principal: Principal, graph: Graph, item: PreviewIn) -> PreviewOut:
    """The facts of ``item`` in ``graph``, one of the caller's own; ``NotFound`` when its refs do not reach it."""
    model = await get_model(session, graph, item.model) if item.model else None
    typed = model is not None and item.type is not None
    reads = {
        "graph": lambda: _graph(session, graph),
        "model": lambda: _model(session, graph, model) if model else None,
        "draft": lambda: _draft(session, model) if model else None,
        "type": lambda: _type(session, graph, model, item.type) if typed else None,  # type: ignore[arg-type]
        "property": lambda: (
            _property(session, model, item.type, item.property)  # type: ignore[arg-type]
            if typed and item.property
            else None
        ),
        "record": lambda: _record(session, model, item.type, item.record) if typed else None,  # type: ignore[arg-type]
        "board": lambda: _board(session, graph, principal, item.board) if item.board else None,
        "load": lambda: _load(session, graph, item.load) if item.load else None,
        "world": lambda: _world(session, graph, item.world or "default"),
        "view": lambda: _view(session, graph, principal, item.section),
    }
    read = reads[item.kind]()
    if read is None:
        raise NotFound(f"A {item.kind} preview needs its refs.")
    return await read
