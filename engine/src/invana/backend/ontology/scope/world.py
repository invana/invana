"""Worlds: the scope a query or an assistant runs in.

A World sees the models it lists and no other, and hides single node or edge
types of those models by lineage key, so a hidden type stays hidden across a
rename. Hiding a node type also hides its edge types and the stitches that
touch it. The Graph's default World is not stored: it sees every model. Its
**Lens** is what it leaves of the global model, computed here::

    world = await create_world(session, graph, WorldIn(name="ports", models=["Ports", "Hubs"]))
    view = await lens(session, graph, world)   # the seen active versions, the stitches, the counts
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import ForeignKey, UniqueConstraint, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, HasId, HasTimestamps
from invana.backend.core.errors import Conflict, NotFound
from invana.backend.graphs.graphs import NAME_PATTERN, Graph
from invana.backend.ontology.errors import WorldInvalid
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.store import actives, list_models
from invana.backend.ontology.stitches import StitchOut, StitchState, list_stitches

DEFAULT_WORLD = "default"


class World(HasId, HasTimestamps, Base):
    """A named scope in a Graph: the models it sees and the types it hides."""

    __tablename__ = "worlds"
    __table_args__ = (UniqueConstraint("graph_id", "name"),)

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]  # unique per Graph; never "default"
    description: Mapped[str] = mapped_column(default="")


class WorldModel(Base):
    """A model a World sees."""

    __tablename__ = "world_models"

    world_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), primary_key=True)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), primary_key=True)


class WorldHiddenType(Base):
    """A node or edge type a World hides, by lineage key."""

    __tablename__ = "world_hidden_types"

    world_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), primary_key=True)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), primary_key=True)
    type_key: Mapped[uuid.UUID] = mapped_column(primary_key=True)


class HiddenType(BaseModel):
    """A type to hide, by model and type name."""

    model: str
    type: str


class HiddenOut(HiddenType):
    """A hidden type, with whether it is a node or an edge type."""

    kind: Literal["node", "edge"]


class WorldIn(BaseModel):
    """A new World."""

    name: str
    description: str = ""
    models: list[str] = []  # the models it sees, by name
    hidden: list[HiddenType] = []


class WorldPatch(BaseModel):
    """What to change on a World; a field left out stays, a list given replaces the old one."""

    name: str | None = None
    description: str | None = None
    models: list[str] | None = None
    hidden: list[HiddenType] | None = None


class WorldSummary(BaseModel):
    """A World as listed."""

    id: uuid.UUID
    name: str
    description: str
    models: list[str]
    hidden: list[HiddenOut]  # a type a later publish dropped is left out
    updated_at: datetime


class LensCounts(BaseModel):
    """What a World's Lens shows and leaves out."""

    models: int  # seen, with an active version
    node_types: int
    edge_types: int
    stitches: int
    hidden_node_types: int  # in the seen models
    hidden_edge_types: int  # hidden, or joining a hidden node type
    hidden_stitches: int  # active stitches with an end it does not show


@dataclass(frozen=True)
class Lens:
    """A World drawn over the global model: each seen model's active version, less what it hides."""

    models: list[tuple[Model, Content]]
    stitches: list[StitchOut]
    counts: LensCounts


def _check_name(name: str) -> str:
    name = name.strip().lower()
    if not NAME_PATTERN.fullmatch(name):
        raise WorldInvalid(
            "A World name is 2 to 63 lowercase letters, digits, '_' or '-', starting with a letter or digit."
        )
    if name == DEFAULT_WORLD:
        raise WorldInvalid(f"{DEFAULT_WORLD!r} is the Graph's own World, which sees every model; pick another name.")
    return name


async def _flush(session: AsyncSession, graph: Graph, name: str) -> None:
    taken = f"{graph.name} already has a World named {name!r}."  # read before a failed flush expires the graph
    try:
        await session.flush()
    except IntegrityError as error:
        raise Conflict(taken) from error


async def _set_scope(
    session: AsyncSession, graph: Graph, world: World, models: list[str], hidden: list[HiddenType]
) -> None:
    by_name = {m.name: m for m in await list_models(session, graph)}
    content = {m.name: c for m, c in await actives(session, graph)}
    for name in models:
        if name not in by_name:
            raise WorldInvalid(f"{graph.name} has no model named {name!r}.")
    keys: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for h in hidden:
        if h.model not in models:
            raise WorldInvalid(f"The World hides {h.model}.{h.type}, but it does not see {h.model}.")
        active = content.get(h.model)
        found = active and next((t for t in [*active.node_types, *active.edge_types] if t.name == h.type), None)
        if not found:
            raise WorldInvalid(f"{h.model}'s active version has no node or edge type named {h.type!r}.")
        keys.add((by_name[h.model].id, found.key))
    await session.execute(delete(WorldModel).where(WorldModel.world_id == world.id))
    await session.execute(delete(WorldHiddenType).where(WorldHiddenType.world_id == world.id))
    session.add_all(WorldModel(world_id=world.id, model_id=by_name[name].id) for name in dict.fromkeys(models))
    session.add_all(WorldHiddenType(world_id=world.id, model_id=m, type_key=k) for m, k in keys)


async def _scope(session: AsyncSession, world: World) -> tuple[set[uuid.UUID], set[tuple[uuid.UUID, uuid.UUID]]]:
    seen = set(await session.scalars(select(WorldModel.model_id).where(WorldModel.world_id == world.id)))
    rows = await session.execute(
        select(WorldHiddenType.model_id, WorldHiddenType.type_key).where(WorldHiddenType.world_id == world.id)
    )
    return seen, {(m, k) for m, k in rows}


async def world_summary(session: AsyncSession, graph: Graph, world: World) -> WorldSummary:
    """``world`` with its models and hidden types by name."""
    seen, hidden = await _scope(session, world)
    content = {m.id: (m, c) for m, c in await actives(session, graph)}
    names = sorted(m.name for m in await list_models(session, graph) if m.id in seen)
    out: list[HiddenOut] = []
    for model_id, key in sorted(hidden):
        if model_id not in content:
            continue
        model, active = content[model_id]
        node = next((t for t in active.node_types if t.key == key), None)
        edge = next((e for e in active.edge_types if e.key == key), None)
        if node or edge:
            out.append(HiddenOut(model=model.name, type=(node or edge).name, kind="node" if node else "edge"))
    return WorldSummary(
        id=world.id,
        name=world.name,
        description=world.description,
        models=names,
        hidden=sorted(out, key=lambda h: (h.model, h.type)),
        updated_at=world.updated_at,
    )


async def list_worlds(session: AsyncSession, graph: Graph) -> list[World]:
    """Every stored World in ``graph``, by name."""
    return list(await session.scalars(select(World).where(World.graph_id == graph.id).order_by(World.name)))


async def get_world(session: AsyncSession, graph: Graph, name: str) -> World:
    """The World named ``name`` in ``graph``, or raise ``NotFound``."""
    world = await session.scalar(select(World).where(World.graph_id == graph.id, World.name == name))
    if world is None:
        raise NotFound(f"{graph.name} has no World named {name!r}.")
    return world


async def create_world(session: AsyncSession, graph: Graph, data: WorldIn) -> World:
    """Create a World after checking its models and hidden types."""
    world = World(graph_id=graph.id, name=_check_name(data.name), description=data.description)
    session.add(world)
    await _flush(session, graph, world.name)
    await _set_scope(session, graph, world, data.models, data.hidden)
    await session.flush()
    return world


async def update_world(session: AsyncSession, graph: Graph, name: str, patch: WorldPatch) -> World:
    """Rename a World, change its description, or replace what it sees or hides."""
    world = await get_world(session, graph, name)
    if patch.name is not None:
        world.name = _check_name(patch.name)
    if patch.description is not None:
        world.description = patch.description
    if patch.models is not None or patch.hidden is not None:
        current = await world_summary(session, graph, world)
        models = patch.models if patch.models is not None else current.models
        hidden = (
            patch.hidden
            if patch.hidden is not None
            else [HiddenType(model=h.model, type=h.type) for h in current.hidden]
        )
        await _set_scope(session, graph, world, models, hidden)
    await _flush(session, graph, world.name)
    return world


async def delete_world(session: AsyncSession, graph: Graph, name: str) -> None:
    """Delete a World."""
    await session.delete(await get_world(session, graph, name))
    await session.flush()


async def lens(session: AsyncSession, graph: Graph, world: World) -> Lens:
    """What ``world`` leaves of the global model, and the counts of what it shows and hides."""
    seen, hidden = await _scope(session, world)
    models: list[tuple[Model, Content]] = []
    shown: set[tuple[str, str]] = set()
    hidden_nodes = hidden_edges = 0
    for model, content in await actives(session, graph):
        if model.id not in seen:
            continue
        nodes = [t for t in content.node_types if (model.id, t.key) not in hidden]
        kept = {t.key for t in nodes}
        edges = [
            e
            for e in content.edge_types
            if (model.id, e.key) not in hidden and e.source_key in kept and e.target_key in kept
        ]
        hidden_nodes += len(content.node_types) - len(nodes)
        hidden_edges += len(content.edge_types) - len(edges)
        shown |= {(model.name, t.name) for t in nodes}
        models.append((model, Content(node_types=nodes, edge_types=edges)))
    active = [s for s in await list_stitches(session, graph) if s.state is StitchState.ACTIVE]
    stitches = [s for s in active if {(s.from_model, s.from_type), (s.to_model, s.to_type)} <= shown]
    counts = LensCounts(
        models=len(models),
        node_types=sum(len(c.node_types) for _, c in models),
        edge_types=sum(len(c.edge_types) for _, c in models),
        stitches=len(stitches),
        hidden_node_types=hidden_nodes,
        hidden_edge_types=hidden_edges,
        hidden_stitches=len(active) - len(stitches),
    )
    return Lens(models=models, stitches=stitches, counts=counts)
