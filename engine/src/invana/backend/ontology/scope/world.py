"""Worlds: the boundary every read of a Graph's data runs in.

A World sees the models it lists and no other, and hides single node or edge
types of those models by lineage key, so a hidden type stays hidden across a
rename. Hiding a node type also hides its edge types and the stitches that
touch it. Per type it picks the time and geo fields its window, box and regions
filter on (``fields.py``) and may set a condition (``conditions.py``); it may be
the neighbourhood of a seed (``neighbourhood.py``). The Graph's default World is
not stored: it sees every model and filters nothing. Its **Lens** is what it
leaves of the global model, computed here; ``scope.py`` compiles it for the
database::

    world = await create_world(session, graph, WorldIn(name="ports", models=["Ports", "Hubs"]))
    view = await lens(session, graph, world)   # the seen active versions, the stitches, the counts
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import ColumnElement, Enum, Float, ForeignKey, Text, UniqueConstraint, delete, select, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.record.recorder import fold_world_usage
from invana.backend.core.db import Base, HasId, HasTimestamps
from invana.backend.core.errors import Conflict, NotFound
from invana.backend.graphs.graphs import NAME_PATTERN, Graph
from invana.backend.ontology.errors import WorldInvalid
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.hierarchy import ancestors
from invana.backend.ontology.models.store import actives, list_models
from invana.backend.ontology.scope.conditions import (
    CONDITION,
    Condition,
    WorldCondition,
    check_condition,
    read_properties,
)
from invana.backend.ontology.scope.fields import FieldIn, FieldKind, FieldOut, WorldField, check_fields
from invana.backend.ontology.scope.neighbourhood import (
    NeighbourhoodIn,
    check_neighbourhood,
    neighbourhood_out,
    resolved,
)
from invana.backend.ontology.stitches import StitchOut, StitchState, list_stitches

DEFAULT_WORLD = "default"


class World(HasId, HasTimestamps, Base):
    """A named scope in a Graph: the models it sees and the types it hides."""

    __tablename__ = "worlds"
    __table_args__ = (UniqueConstraint("graph_id", "name"),)

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]  # unique per Graph; never "default"
    description: Mapped[str] = mapped_column(default="")
    window_from: Mapped[datetime | None]  # UTC; time fields on or after
    window_to: Mapped[datetime | None]  # UTC; time fields on or before
    bbox: Mapped[list[float] | None] = mapped_column(ARRAY(Float))  # south, west, north, east; node types' geo inside
    regions: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default=text("'{}'"))
    include_missing: Mapped[bool] = mapped_column(default=False, server_default=text("false"))  # absent values pass
    neighbourhood: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))  # by lineage keys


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


class LossKind(StrEnum):
    """What a publish took from a type a World shows."""

    PLACE = "place"  # the latitude and longitude the World's area is read from
    CONDITION = "condition"  # the rest: something the type inherited from a parent it no longer has
    TIME = "time"  # a time or period field
    REGION = "region"
    HIDDEN = "hidden"


class WorldLoss(Base):
    """A filter a publish took from a node type a World shows, by lineage key.

    Nothing in the published versions says the type ever had it, so publish keeps it here. The World refuses reads
    while the type is shown and still without it; changing that part of the World forgets the row.
    """

    __tablename__ = "world_losses"

    world_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), primary_key=True)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), primary_key=True)
    type_key: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    kind: Mapped[LossKind] = mapped_column(
        Enum(LossKind, name="world_loss_kind", values_callable=lambda e: [m.value for m in e]), primary_key=True
    )
    name: Mapped[str] = mapped_column(primary_key=True)  # what the refusal names
    source_key: Mapped[uuid.UUID]  # the parent it came from; the type itself for a place


class HiddenType(BaseModel):
    """A type to hide, by model and type name."""

    model: str
    type: str


class HiddenOut(HiddenType):
    """A hidden type, with whether it is a node or an edge type."""

    kind: Literal["node", "edge"]


def _utc(value: datetime | None) -> datetime | None:
    """A window end in UTC; one given without a zone is read as UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


Bbox = list[float]  # south, west, north, east


class WorldIn(BaseModel):
    """A new World."""

    name: str
    description: str = ""
    models: list[str] = []  # the models it sees, by name
    hidden: list[HiddenType] = []
    fields: list[FieldIn] = []
    window_from: datetime | None = None
    window_to: datetime | None = None
    bbox: Bbox | None = Field(default=None, min_length=4, max_length=4)
    regions: list[str] = []
    include_missing: bool = False
    conditions: dict[str, Condition] = {}  # Model.type or Model.edge → the condition its elements must pass
    neighbourhood: NeighbourhoodIn | None = None

    utc_window = field_validator("window_from", "window_to")(_utc)


class WorldPatch(BaseModel):
    """What to change on a World; a field left out stays, a list given replaces the old one.

    The window, box and neighbourhood are replaced whole: send both window ends (or none), the whole box (or none)
    and the whole neighbourhood (or none).

    A filter that uses something the active versions no longer have is kept, and reads stay refused, until the save
    chooses another for that type, or sends ``drop_gone``.
    """

    name: str | None = None
    description: str | None = None
    models: list[str] | None = None
    hidden: list[HiddenType] | None = None
    fields: list[FieldIn] | None = None
    window_from: datetime | None = None
    window_to: datetime | None = None
    bbox: Bbox | None = Field(default=None, min_length=4, max_length=4)
    regions: list[str] | None = None
    include_missing: bool | None = None
    conditions: dict[str, Condition] | None = None
    neighbourhood: NeighbourhoodIn | None = None
    set_window: bool = False  # replace the window with window_from and window_to, either of which may be none
    set_bbox: bool = False  # replace the box with bbox, which may be none
    set_neighbourhood: bool = False  # replace the neighbourhood with neighbourhood, which may be none
    drop_gone: bool = False  # remove each filter that uses something gone, and accept what publishes took

    utc_window = field_validator("window_from", "window_to")(_utc)


class WorldSummary(BaseModel):
    """A World as listed."""

    id: uuid.UUID
    name: str
    description: str
    models: list[str]
    hidden: list[HiddenOut]  # a type a later publish dropped is left out
    fields: list[FieldOut]  # one whose property a later publish dropped is not ok
    window_from: datetime | None
    window_to: datetime | None
    bbox: Bbox | None
    regions: list[str]
    include_missing: bool
    conditions: dict[str, Condition]  # a type a later publish dropped is left out
    neighbourhood: NeighbourhoodIn | None  # none once its seed type is gone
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
    hidden: list[str]  # the types it hides, as Model.Type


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


@dataclass(frozen=True)
class Shape:
    """What a World sees and filters, as a save sets it whole."""

    models: list[str]
    hidden: list[HiddenType]
    fields: list[FieldIn]
    conditions: dict[str, Condition]
    neighbourhood: NeighbourhoodIn | None


async def _set_scope(session: AsyncSession, graph: Graph, world: World, shape: Shape) -> None:
    """Replace what ``world`` sees and filters with ``shape``, after checking each part against the active
    versions; a condition and the neighbourhood are checked against the World's new Lens."""
    models, hidden, fields = shape.models, shape.hidden, shape.fields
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
    seen = {name: (by_name[name], content[name]) for name in models if name in content}
    rows = check_fields(fields, seen, keys)
    for table in (WorldModel, WorldHiddenType, WorldField, WorldCondition):
        await session.execute(delete(table).where(table.world_id == world.id))
    session.add_all(WorldModel(world_id=world.id, model_id=by_name[name].id) for name in dict.fromkeys(models))
    session.add_all(WorldHiddenType(world_id=world.id, model_id=m, type_key=k) for m, k in keys)
    for row in rows:
        row.world_id = world.id
    session.add_all(rows)
    await session.flush()
    shown = (await lens(session, graph, world)).models
    for name, condition in shape.conditions.items():
        model, _, type_name = name.partition(".")
        types = [(m, t) for m, c in shown if m.name == model for t in [*c.node_types, *c.edge_types]]
        found = next(((m, t) for m, t in types if t.name == type_name), None)
        if found is None:
            raise WorldInvalid(f"The World sets a condition on {name}, which it does not show.")
        check_condition(name, found[1], condition)
        session.add(
            WorldCondition(
                world_id=world.id,
                model_id=found[0].id,
                type_key=found[1].key,
                condition=condition.model_dump(mode="json"),
            )
        )
    world.neighbourhood = check_neighbourhood(shape.neighbourhood, shown) if shape.neighbourhood is not None else None


async def world_fields(session: AsyncSession, world: World) -> list[WorldField]:
    """The fields ``world`` set, as stored."""
    return list(await session.scalars(select(WorldField).where(WorldField.world_id == world.id)))


async def world_conditions(session: AsyncSession, world: World) -> list[WorldCondition]:
    """The conditions ``world`` set, as stored."""
    return list(await session.scalars(select(WorldCondition).where(WorldCondition.world_id == world.id)))


async def world_losses(session: AsyncSession, world: World) -> list[WorldLoss]:
    """What publishes have taken from the types ``world`` shows."""
    return list(await session.scalars(select(WorldLoss).where(WorldLoss.world_id == world.id).order_by(WorldLoss.name)))


async def _forget_losses(session: AsyncSession, world: World, *where: ColumnElement[bool]) -> None:
    await session.execute(delete(WorldLoss).where(WorldLoss.world_id == world.id, *where))


def field_group(field: FieldKind) -> LossKind:
    """Which filter a field is part of: the window's or the regions'."""
    return LossKind.REGION if field is FieldKind.REGION else LossKind.TIME


@dataclass
class _Gone:
    """The filters of a World that use something a type it shows no longer has, as stored. They refuse its reads."""

    fields: dict[tuple[str, LossKind], list[WorldField]]  # by Model.type; a period's two ends stay together
    conditions: dict[str, WorldCondition]  # by Model.type
    neighbourhood: dict[str, Any] | None
    absent: list[WorldField | WorldCondition | WorldHiddenType]  # on types that are gone: every save keeps them
    lost: set[LossKind]  # the time and region filters publishes took, that still refuse reads


async def _lost_groups(session: AsyncSession, graph: Graph, world: World) -> set[LossKind]:
    """Which of the window's and the regions' filters a shown type has lost with a parent it is no longer under."""
    chains = {
        (model.id, t.key): {t.key, *(a.key for a in (ancestors(content, t) if t in content.node_types else []))}
        for model, content in (await lens(session, graph, world)).models
        for t in [*content.node_types, *content.edge_types]
    }
    return {
        loss.kind
        for loss in await world_losses(session, world)
        if loss.kind in (LossKind.TIME, LossKind.REGION)
        and (chain := chains.get((loss.model_id, loss.type_key))) is not None
        and loss.source_key not in chain
    }


async def _gone(session: AsyncSession, graph: Graph, world: World) -> _Gone:
    """What of ``world`` is broken. A filter on a type that is itself gone is not: what its subtypes lose with it is
    kept by the publish that took it (``WorldLoss``). It is kept as stored all the same, so it applies again if an
    older version that has the type is published."""
    content = {m.id: (m, c) for m, c in await actives(session, graph)}

    def shape(model_id: uuid.UUID, key: uuid.UUID) -> tuple[str, set[str]] | None:
        if model_id not in content:
            return None
        model, active = content[model_id]
        found = next((t for t in [*active.node_types, *active.edge_types] if t.key == key), None)
        return (f"{model.name}.{found.name}", {p.name for p in found.properties}) if found else None

    absent: list[WorldField | WorldCondition | WorldHiddenType] = [
        WorldHiddenType(world_id=world.id, model_id=m, type_key=k)
        for m, k in (await world_sees(session, world))[1]
        if shape(m, k) is None
    ]
    groups: dict[tuple[str, LossKind], list[WorldField]] = {}
    broken: set[tuple[str, LossKind]] = set()
    for row in await world_fields(session, world):
        stored_field = WorldField(
            world_id=world.id, model_id=row.model_id, type_key=row.type_key, field=row.field, property=row.property
        )
        if (found := shape(row.model_id, row.type_key)) is None:
            absent.append(stored_field)
            continue
        key = (found[0], field_group(row.field))
        groups.setdefault(key, []).append(stored_field)
        if row.property not in found[1]:
            broken.add(key)
    conditions = {}
    for row in await world_conditions(session, world):
        found = shape(row.model_id, row.type_key)
        stored_condition = WorldCondition(
            world_id=world.id, model_id=row.model_id, type_key=row.type_key, condition=row.condition
        )
        if found is None:
            absent.append(stored_condition)
        elif not read_properties(CONDITION.validate_python(row.condition)) <= found[1]:
            conditions[found[0]] = stored_condition
    stored = world.neighbourhood
    if stored is not None and not resolved(stored, (await lens(session, graph, world)).models)[1]:
        stored = None
    lost = await _lost_groups(session, graph, world)
    return _Gone({k: v for k, v in groups.items() if k in broken}, conditions, stored, absent, lost)


def _replaced(gone: _Gone, patch: WorldPatch) -> tuple[set[tuple[str, LossKind]], set[str]]:
    """The broken fields and conditions ``patch`` chooses something else for.

    A draft cannot hold a field whose property is gone, so a list without it says nothing about it, and the stored
    ones sent back choose nothing. A condition is shown to whoever saves: one left out of the list is removed.
    """
    fields = {
        (name, group)
        for (name, group), rows in gone.fields.items()
        if not {
            (f.field, f.property)
            for f in patch.fields or []
            if (f"{f.model}.{f.type}", field_group(f.field)) == (name, group)
        }
        <= {(r.field, r.property) for r in rows}
    }
    conditions = set()
    if patch.conditions is not None:
        for name, row in gone.conditions.items():
            sent = patch.conditions.get(name)
            if sent is None or sent.model_dump(mode="json") != row.condition:
                conditions.add(name)
    return fields, conditions


async def _ruled_as(session: AsyncSession, world: World) -> dict[tuple[str, uuid.UUID, uuid.UUID], Any]:
    """What ``world`` sets on each type, by the kind of loss it answers: what a save is compared by."""
    found: dict[tuple[str, uuid.UUID, uuid.UUID], Any] = {}
    for row in await world_conditions(session, world):
        found[(LossKind.CONDITION, row.model_id, row.type_key)] = row.condition
    for field in await world_fields(session, world):
        found.setdefault((field_group(field.field), field.model_id, field.type_key), {})[field.field] = field.property
    for model_id, key in (await world_sees(session, world))[1]:
        found[(LossKind.HIDDEN, model_id, key)] = True
    return found


async def _forget_replaced(session: AsyncSession, world: World, before: dict) -> None:
    """Forget each loss a save chose something for, on the type that lost it: not on the parent it came from."""
    after = await _ruled_as(session, world)
    for loss in await world_losses(session, world):
        key = (loss.kind, loss.model_id, loss.type_key)
        if before.get(key) != after.get(key):
            await session.delete(loss)


async def world_sees(session: AsyncSession, world: World) -> tuple[set[uuid.UUID], set[tuple[uuid.UUID, uuid.UUID]]]:
    seen = set(await session.scalars(select(WorldModel.model_id).where(WorldModel.world_id == world.id)))
    rows = await session.execute(
        select(WorldHiddenType.model_id, WorldHiddenType.type_key).where(WorldHiddenType.world_id == world.id)
    )
    return seen, {(m, k) for m, k in rows}


async def world_summary(session: AsyncSession, graph: Graph, world: World) -> WorldSummary:
    """``world`` with its models and hidden types by name."""
    seen, hidden = await world_sees(session, world)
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
    fields: list[FieldOut] = []
    for row in await world_fields(session, world):
        if row.model_id not in content:
            continue
        model, active = content[row.model_id]
        node = next((t for t in active.node_types if t.key == row.type_key), None)
        shape = node or next((e for e in active.edge_types if e.key == row.type_key), None)
        if shape is not None:
            ok = any(p.name == row.property for p in shape.properties)
            fields.append(
                FieldOut(
                    model=model.name,
                    type=shape.name,
                    field=row.field,
                    property=row.property,
                    kind="node" if node else "edge",
                    ok=ok,
                )
            )
    conditions: dict[str, Condition] = {}
    for row in await world_conditions(session, world):
        if row.model_id not in content:
            continue
        model, active = content[row.model_id]
        shape = next((t for t in [*active.node_types, *active.edge_types] if t.key == row.type_key), None)
        if shape is not None:
            conditions[f"{model.name}.{shape.name}"] = CONDITION.validate_python(row.condition)
    return WorldSummary(
        id=world.id,
        name=world.name,
        description=world.description,
        models=names,
        hidden=sorted(out, key=lambda h: (h.model, h.type)),
        fields=sorted(fields, key=lambda f: (f.model, f.type, f.field)),
        window_from=world.window_from,
        window_to=world.window_to,
        bbox=list(world.bbox) if world.bbox else None,
        regions=list(world.regions or []),
        include_missing=world.include_missing,
        conditions=dict(sorted(conditions.items())),
        neighbourhood=neighbourhood_out(world.neighbourhood, list(content.values())) if world.neighbourhood else None,
        updated_at=world.updated_at,
    )


def _check_bounds(world: World) -> None:
    if world.window_from and world.window_to and world.window_from > world.window_to:
        raise WorldInvalid(f"The window starts on {world.window_from}, after it ends on {world.window_to}.")
    if world.bbox:
        south, west, north, east = world.bbox
        if not (-90 <= south <= north <= 90) or not (-180 <= west <= 180 and -180 <= east <= 180):
            raise WorldInvalid("A box is south ≤ north within ±90 and west, east within ±180.")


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
    """Create a World after checking what it sees and filters."""
    world = World(
        graph_id=graph.id,
        name=_check_name(data.name),
        description=data.description,
        window_from=data.window_from,
        window_to=data.window_to,
        bbox=data.bbox,
        regions=data.regions,
        include_missing=data.include_missing,
    )
    _check_bounds(world)
    session.add(world)
    await _flush(session, graph, world.name)
    await _set_scope(
        session, graph, world, Shape(data.models, data.hidden, data.fields, data.conditions, data.neighbourhood)
    )
    await session.flush()
    return world


@dataclass
class _Left:
    """What of a World is still broken after the choices a save made."""

    neighbourhood: dict[str, Any] | None
    fields: dict[tuple[str, LossKind], list[WorldField]]
    conditions: dict[str, WorldCondition]
    absent: list[WorldField | WorldCondition | WorldHiddenType]


async def _reshape(session: AsyncSession, graph: Graph, world: World, patch: WorldPatch, left: _Left) -> None:
    """Replace what ``world`` sees and filters with what ``patch`` sends, keeping what it leaves out. What is still
    broken is not checked again: it is put back as stored, or left out with ``drop_gone``."""
    reshaped = (patch.models, patch.hidden, patch.fields, patch.conditions)
    if not (any(part is not None for part in reshaped) or patch.set_neighbourhood or patch.drop_gone):
        return
    before = await _ruled_as(session, world)
    current = await world_summary(session, graph, world)
    models = patch.models if patch.models is not None else current.models
    hidden = (
        patch.hidden if patch.hidden is not None else [HiddenType(model=h.model, type=h.type) for h in current.hidden]
    )
    hidden_names = {(h.model, h.type) for h in hidden}
    fields = (
        patch.fields
        if patch.fields is not None
        else [  # kept while their type is still seen and shown
            FieldIn(model=f.model, type=f.type, field=f.field, property=f.property)
            for f in current.fields
            if f.ok and f.model in models and (f.model, f.type) not in hidden_names
        ]
    )
    conditions = (
        patch.conditions
        if patch.conditions is not None
        else {  # kept while their type is still seen and shown
            name: c
            for name, c in current.conditions.items()
            if name.partition(".")[0] in models and tuple(name.split(".", 1)) not in hidden_names
        }
    )
    fields = [f for f in fields if (f"{f.model}.{f.type}", field_group(f.field)) not in left.fields]
    conditions = {n: c for n, c in conditions.items() if n not in left.conditions}
    neighbourhood = patch.neighbourhood if patch.set_neighbourhood else current.neighbourhood
    kept_rule = None if patch.set_neighbourhood else left.neighbourhood
    if kept_rule is not None and not patch.drop_gone:
        neighbourhood = None  # put back as stored below
    elif kept_rule is not None and neighbourhood is not None:
        try:
            check_neighbourhood(neighbourhood, (await lens(session, graph, world)).models)
        except WorldInvalid as error:
            raise WorldInvalid(
                f"The neighbourhood cannot stay without what is gone. {error} Choose it again, or switch it off."
            ) from error
    await _set_scope(session, graph, world, Shape(models, hidden, fields, conditions, neighbourhood))
    seen, now_hidden = await world_sees(session, world)
    broken = (
        [] if patch.drop_gone else [*(r for group in left.fields.values() for r in group), *left.conditions.values()]
    )
    # a model no longer seen takes what was stored for it; a type the save now hides takes its filters
    session.add_all(r for r in left.absent if r.model_id in seen)
    session.add_all(r for r in broken if r.model_id in seen and (r.model_id, r.type_key) not in now_hidden)
    if kept_rule is not None and not patch.drop_gone:
        world.neighbourhood = kept_rule
    await session.flush()
    await _forget_replaced(session, world, before)
    await _forget_losses(session, world, WorldLoss.model_id.not_in(seen))


async def update_world(session: AsyncSession, graph: Graph, name: str, patch: WorldPatch) -> World:
    """Rename a World, change its description, or replace what it sees, hides or filters."""
    world = await get_world(session, graph, name)
    gone = await _gone(session, graph, world)
    chosen_fields, chosen_conditions = _replaced(gone, patch)
    # what stays broken: not checked again, and put back as stored unless ``drop_gone``
    fields_left = {k: v for k, v in gone.fields.items() if k not in chosen_fields}
    conditions_left = {k: v for k, v in gone.conditions.items() if k not in chosen_conditions}
    if patch.name is not None:
        world.name = _check_name(patch.name)
    if patch.description is not None:
        world.description = patch.description
    held = set() if patch.drop_gone else {group for _, group in fields_left} | gone.lost
    emptied = patch.window_from is None and patch.window_to is None
    if patch.set_window and not (emptied and LossKind.TIME in held):
        world.window_from, world.window_to = patch.window_from, patch.window_to
    if patch.set_bbox and patch.bbox != world.bbox:  # the same box sent again leaves a lost place lost
        world.bbox = patch.bbox
        await _forget_losses(session, world, WorldLoss.kind == LossKind.PLACE)
    if patch.regions is not None and (patch.regions or LossKind.REGION not in held):
        world.regions = patch.regions
    if patch.include_missing is not None:
        world.include_missing = patch.include_missing
    _check_bounds(world)
    if patch.drop_gone:
        await _forget_losses(session, world)
    await _reshape(session, graph, world, patch, _Left(gone.neighbourhood, fields_left, conditions_left, gone.absent))
    await _flush(session, graph, world.name)
    return world


async def delete_world(session: AsyncSession, graph: Graph, name: str) -> None:
    """Delete a World; its usage folds into the rows with no World."""
    world = await get_world(session, graph, name)
    await fold_world_usage(session, world.id)
    await session.delete(world)
    await session.flush()


async def world_lens(session: AsyncSession, graph: Graph, name: str | None) -> tuple[World | None, Lens]:
    """The World a query runs in and its Lens; no name, or ``default``, is the default World, which sees every model."""
    if name in (None, DEFAULT_WORLD):
        return None, await lens(session, graph, None)
    world = await get_world(session, graph, name)
    return world, await lens(session, graph, world)


async def lens(session: AsyncSession, graph: Graph, world: World | None) -> Lens:
    """What ``world`` leaves of the global model, and the counts of what it shows and hides; ``None`` sees all."""
    if world is None:
        seen = {m.id for m in await list_models(session, graph)}
        hidden: set[tuple[uuid.UUID, uuid.UUID]] = set()
    else:
        seen, hidden = await world_sees(session, world)
    models: list[tuple[Model, Content]] = []
    shown: set[tuple[str, str]] = set()
    hidden_nodes = hidden_edges = 0
    hidden_names: list[str] = []
    for model, content in await actives(session, graph):
        if model.id not in seen:
            continue
        nodes = [  # hiding a type hides its subtypes
            t
            for t in content.node_types
            if not any((model.id, k) in hidden for k in (t.key, *(a.key for a in ancestors(content, t))))
        ]
        kept = {t.key for t in nodes}
        edges = [
            e
            for e in content.edge_types
            if (model.id, e.key) not in hidden and e.source_key in kept and e.target_key in kept
        ]
        hidden_nodes += len(content.node_types) - len(nodes)
        hidden_edges += len(content.edge_types) - len(edges)
        kept_edges = {e.key for e in edges}
        hidden_names += [f"{model.name}.{t.name}" for t in content.node_types if t.key not in kept]
        hidden_names += [f"{model.name}.{e.name}" for e in content.edge_types if e.key not in kept_edges]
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
    return Lens(models=models, stitches=stitches, counts=counts, hidden=sorted(hidden_names))
