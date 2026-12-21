"""Stitches: links between two models of one Graph.

An **anchor** says two node types are the same thing, joined on a property
pair; a **relationship** is an edge type the database holds between two node
types of different models. A stitch belongs to the Graph, not to a model's
versions: an admin declares it and it is active at once. Its ends are node type
keys, so it survives a rename; a publish whose version no longer has an end
marks it ``removed``, kept for history::

    check = await check_stitch(session, graph, connector, data)   # matched values, or whether the data holds it
    held = await check_edge_type(session, model, connector, data)  # inside one model: whether the data has it
    stitch = await declare_stitch(session, graph, connector, data, created_by=user.id)
    await remove_dropped_stitches(session, model, content)         # on publish
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import DateTime, Enum, ForeignKey, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import PROFILE_SAMPLE, Join
from invana.backend.connectors.sources.graph.tools import PROFILE_DATA
from invana.backend.connectors.tools import Feature, feature
from invana.backend.core.db import Base, HasId, HasTimestamps, utcnow
from invana.backend.core.errors import InvanaError, NotFound
from invana.backend.core.logging import get_logger
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import StitchInvalid
from invana.backend.ontology.models.base import Content, Model, ModelVersion, NodeType, NodeTypeShape
from invana.backend.ontology.models.store import (
    active_version,
    actives,
    draft_version,
    list_models,
    version_content,
    version_view,
)

log = get_logger(__name__)

CHECK_STITCH = Feature("check_stitch", "Check a stitch against the data", (PROFILE_DATA,))
SUGGEST_ANCHORS = Feature("suggest_anchors", "Suggest anchor stitches", (PROFILE_DATA,))
CHECK_EDGE_TYPE = Feature("check_edge_type", "Check an edge type against the data", (PROFILE_DATA,))


class StitchKind(StrEnum):
    """What a stitch says about its ends."""

    ANCHOR = "anchor"  # the same thing, joined on a property pair
    RELATIONSHIP = "relationship"  # an edge type across models


class StitchMatch(StrEnum):
    """How an anchor compares its property values."""

    EXACT = "exact"
    CASE_INSENSITIVE = "case_insensitive"


class StitchState(StrEnum):
    """Whether both ends are still in their models' active versions."""

    ACTIVE = "active"
    REMOVED = "removed"


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class Stitch(HasId, HasTimestamps, Base):
    """A link between node types of two models in one Graph."""

    __tablename__ = "ontology_stitches"

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[StitchKind] = mapped_column(_enum(StitchKind, "ontology_stitch_kind"))
    from_model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"))
    from_type_key: Mapped[uuid.UUID]
    to_model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"))
    to_type_key: Mapped[uuid.UUID]
    from_property: Mapped[str | None]  # anchor: the pair it joins on, by property name
    to_property: Mapped[str | None]
    match: Mapped[StitchMatch | None] = mapped_column(_enum(StitchMatch, "ontology_stitch_match"))
    name: Mapped[str | None]  # relationship: the edge type across models
    type: Mapped[str | None]  # relationship: in the database
    crossable: Mapped[bool] = mapped_column(default=True)
    state: Mapped[StitchState] = mapped_column(_enum(StitchState, "ontology_stitch_state"), default=StitchState.ACTIVE)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    crossings: Mapped[int | None]  # edges or matching nodes at the last count; null until counted
    counted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StitchIn(BaseModel):
    """A stitch to declare, its ends by model and node type name."""

    kind: StitchKind
    from_model: str
    from_type: str
    to_model: str
    to_type: str
    from_property: str | None = None  # anchor
    to_property: str | None = None  # anchor
    match: StitchMatch = StitchMatch.EXACT  # anchor
    name: str | None = None  # relationship; the type when absent
    type: str | None = None  # relationship
    crossable: bool = True


class StitchPatch(BaseModel):
    """What to change on a stitch; a field left out stays."""

    name: str | None = None
    crossable: bool | None = None


class StitchCheck(BaseModel):
    """What a stitch would join in the data."""

    matched: int | None = None  # anchor: sampled values found on both sides
    from_sampled: int | None = None
    to_sampled: int | None = None
    holds: bool | None = None  # relationship: whether the data has the type between the two labels


class EdgeTypeCheckIn(BaseModel):
    """An edge type inside one model, as Connect would add it: its ends by node type name."""

    source: str
    target: str
    type: str  # the relationship type in the database


class EdgeTypeCheck(BaseModel):
    """Whether the data has an edge type between its two labels, read from a sample."""

    holds: bool
    sampled: int  # relationships of the type read to decide


class StitchOut(BaseModel):
    """A stitch, its ends by model and node type name."""

    id: uuid.UUID
    kind: StitchKind
    from_model: str
    from_type: str
    to_model: str
    to_type: str
    from_property: str | None
    to_property: str | None
    match: StitchMatch | None
    name: str | None
    type: str | None
    crossable: bool
    state: StitchState
    gone: Literal["from", "to"] | None  # a removed stitch: the end that went; null while active
    crossings: int | None  # edges or matching nodes at the last count; null until counted, 0 is no data
    counted_at: datetime | None


class Suggestion(BaseModel):
    """An anchor the data suggests: two key properties whose sampled values overlap."""

    from_model: str
    from_type: str
    from_property: str
    to_model: str
    to_type: str
    to_property: str
    matched: int
    from_sampled: int
    to_sampled: int


@dataclass(frozen=True)
class _End:
    model: Model
    type: NodeTypeShape


async def _end(models: list[tuple[Model, Content]], model: str, type_name: str) -> _End:
    for m, content in models:
        if m.name == model:
            found = next((t for t in content.node_types if t.name == type_name), None)
            if found is None:
                raise StitchInvalid(f"{model}'s active version has no node type named {type_name!r}.")
            return _End(model=m, type=found)
    raise StitchInvalid(f"{model} has no active version; publish it before stitching to it.")


def _key(value: Any, match: StitchMatch) -> str:
    if match is StitchMatch.CASE_INSENSITIVE and isinstance(value, str):
        return value.casefold()
    return json.dumps(value, sort_keys=True, default=str)


def _db_key(end: _End, prop: str | None) -> str:
    found = next((p for p in end.type.properties if p.name == prop), None)
    if found is None:
        raise StitchInvalid(f"{end.type.name} does not declare a property named {prop!r}.")
    return found.db_key


async def _resolve(session: AsyncSession, graph: Graph, data: StitchIn) -> tuple[_End, _End]:
    if data.from_model == data.to_model:
        raise StitchInvalid("A stitch joins two different models; inside one model, use an edge type.")
    models = await actives(session, graph)
    return await _end(models, data.from_model, data.from_type), await _end(models, data.to_model, data.to_type)


@feature(CHECK_STITCH)
async def check_stitch(session: AsyncSession, graph: Graph, connector: Guarded, data: StitchIn) -> StitchCheck:
    """What ``data`` would join: matching values for an anchor, whether the data holds a relationship."""
    source, target = await _resolve(session, graph, data)
    if data.kind is StitchKind.ANCHOR:
        left = await connector.distinct_values(source.type.db_label, _db_key(source, data.from_property))
        right = await connector.distinct_values(target.type.db_label, _db_key(target, data.to_property))
        matched = {_key(v, data.match) for v in left} & {_key(v, data.match) for v in right}
        return StitchCheck(matched=len(matched), from_sampled=len(left), to_sampled=len(right))
    if not data.type:
        raise StitchInvalid("A relationship stitch names the relationship type it reads.")
    join = Join(type=data.type, source=source.type.db_label, target=target.type.db_label)
    return StitchCheck(holds=join in await connector.joins([data.type]))


@feature(CHECK_EDGE_TYPE)
async def check_edge_type(
    session: AsyncSession, model: Model, connector: Guarded, data: EdgeTypeCheckIn
) -> EdgeTypeCheck:
    """Whether the data has ``data.type`` from ``data.source`` to ``data.target``, ends named as the draft names them.

    Without a draft, the active version's names are used.

    Read from up to ``PROFILE_SAMPLE`` relationships of the type, so a rare pair can read as not held.
    """
    version = await draft_version(session, model) or await active_version(session, model)
    if version is None:
        raise NotFound(f"{model.name} has no draft and no active version.")
    content = await version_content(session, version)
    ends = [content.node_type_named(name) for name in (data.source, data.target)]
    missing = [name for name, end in zip((data.source, data.target), ends, strict=True) if end is None]
    if missing:
        raise NotFound(f"{model.name} has no node type {', '.join(missing)}.")
    source, target = ends
    join = Join(type=data.type, source=source.db_label, target=target.db_label)
    return EdgeTypeCheck(holds=join in await connector.joins([data.type]), sampled=PROFILE_SAMPLE)


async def _in_active(session: AsyncSession, model_id: uuid.UUID, key: uuid.UUID) -> bool:
    """Whether the model's active version still has the node type ``key``."""
    model = await session.get(Model, model_id)
    version = await active_version(session, model) if model else None
    if version is None:
        return False
    return any(t.key == key for t in (await version_content(session, version)).node_types)


async def _out(session: AsyncSession, stitch: Stitch) -> StitchOut:
    async def end(model_id: uuid.UUID, key: uuid.UUID) -> tuple[str, str]:
        model = await session.get(Model, model_id)
        row = await session.scalar(
            select(NodeType)
            .join(ModelVersion, NodeType.version_id == ModelVersion.id)
            .where(ModelVersion.model_id == model_id, NodeType.key == key)
            .order_by(ModelVersion.number.desc())
            .limit(1)
        )
        return (model.name if model else "?"), (row.name if row else "?")

    from_model, from_type = await end(stitch.from_model_id, stitch.from_type_key)
    to_model, to_type = await end(stitch.to_model_id, stitch.to_type_key)
    gone: Literal["from", "to"] | None = None
    if stitch.state is StitchState.REMOVED:
        gone = "from" if not await _in_active(session, stitch.from_model_id, stitch.from_type_key) else "to"
    return StitchOut(
        id=stitch.id,
        kind=stitch.kind,
        from_model=from_model,
        from_type=from_type,
        to_model=to_model,
        to_type=to_type,
        from_property=stitch.from_property,
        to_property=stitch.to_property,
        match=stitch.match,
        name=stitch.name,
        type=stitch.type,
        crossable=stitch.crossable,
        state=stitch.state,
        gone=gone,
        crossings=stitch.crossings,
        counted_at=stitch.counted_at,
    )


async def list_stitches(session: AsyncSession, graph: Graph) -> list[StitchOut]:
    """Every stitch in ``graph``, active and removed, oldest first."""
    rows = await session.scalars(select(Stitch).where(Stitch.graph_id == graph.id).order_by(Stitch.id))
    return [await _out(session, s) for s in rows]


async def declare_stitch(
    session: AsyncSession,
    graph: Graph,
    connector: Guarded,
    data: StitchIn,
    *,
    created_by: uuid.UUID | None = None,
) -> StitchOut:
    """Declare a stitch after checking its ends, and for a relationship that the data holds it."""
    source, target = await _resolve(session, graph, data)
    check = await check_stitch(session, graph, connector, data)
    if data.kind is StitchKind.RELATIONSHIP and not check.holds:
        raise StitchInvalid(
            f"The data has no {data.type} relationships from {source.type.db_label} to {target.type.db_label}."
        )
    anchor = data.kind is StitchKind.ANCHOR
    stitch = Stitch(
        graph_id=graph.id,
        kind=data.kind,
        from_model_id=source.model.id,
        from_type_key=source.type.key,
        to_model_id=target.model.id,
        to_type_key=target.type.key,
        from_property=data.from_property if anchor else None,
        to_property=data.to_property if anchor else None,
        match=data.match if anchor else None,
        name=None if anchor else (data.name or data.type),
        type=None if anchor else data.type,
        crossable=data.crossable,
    )
    for other in await session.scalars(select(Stitch).where(Stitch.graph_id == graph.id)):
        same = (other.kind, other.from_type_key, other.to_type_key, other.from_property, other.to_property, other.type)
        if same == (
            stitch.kind,
            stitch.from_type_key,
            stitch.to_type_key,
            stitch.from_property,
            stitch.to_property,
            stitch.type,
        ):
            raise StitchInvalid("That stitch is already declared.")
        if stitch.name and other.name == stitch.name:
            raise StitchInvalid(f"{graph.name} already has a stitch named {stitch.name!r}.")
    session.add(stitch)
    await _count(session, stitch, connector)
    await session.flush()
    return await _out(session, stitch)


async def _get(session: AsyncSession, graph: Graph, stitch_id: uuid.UUID) -> Stitch:
    stitch = await session.get(Stitch, stitch_id)
    if stitch is None or stitch.graph_id != graph.id:
        raise NotFound(f"{graph.name} has no such stitch.")
    return stitch


async def update_stitch(session: AsyncSession, graph: Graph, stitch_id: uuid.UUID, patch: StitchPatch) -> StitchOut:
    """Rename a relationship stitch or change whether queries may cross it."""
    stitch = await _get(session, graph, stitch_id)
    if patch.name is not None:
        if stitch.kind is StitchKind.ANCHOR:
            raise StitchInvalid("An anchor stitch has no name.")
        stitch.name = patch.name
    if patch.crossable is not None:
        stitch.crossable = patch.crossable
    await session.flush()
    return await _out(session, stitch)


async def delete_stitch(session: AsyncSession, graph: Graph, stitch_id: uuid.UUID) -> None:
    """Delete a stitch."""
    await session.delete(await _get(session, graph, stitch_id))
    await session.flush()


async def _touching(session: AsyncSession, model: Model) -> list[Stitch]:
    rows = await session.scalars(
        select(Stitch).where(
            Stitch.state == StitchState.ACTIVE,
            or_(Stitch.from_model_id == model.id, Stitch.to_model_id == model.id),
        )
    )
    return list(rows)


def _dropped(stitch: Stitch, model: Model, content: Content) -> bool:
    keys = {t.key for t in content.node_types}
    ends = [(stitch.from_model_id, stitch.from_type_key), (stitch.to_model_id, stitch.to_type_key)]
    return any(model_id == model.id and key not in keys for model_id, key in ends)


async def stitches_dropped_by(session: AsyncSession, model: Model, content: Content) -> list[StitchOut]:
    """The active stitches publishing ``content`` as ``model``'s version would mark removed."""
    return [await _out(session, s) for s in await _touching(session, model) if _dropped(s, model, content)]


async def stitches_kept_by(session: AsyncSession, model: Model, content: Content) -> tuple[int, int]:
    """Of the active stitches with an end in ``model``, how many publishing ``content`` keeps, and how many in all."""
    touching = await _touching(session, model)
    return sum(not _dropped(s, model, content) for s in touching), len(touching)


async def remove_dropped_stitches(session: AsyncSession, model: Model, content: Content) -> None:
    """Mark removed every active stitch whose end in ``model`` is not in ``content``; on publish."""
    for stitch in await _touching(session, model):
        if _dropped(stitch, model, content):
            stitch.state = StitchState.REMOVED
    await session.flush()


async def _suggestable(session: AsyncSession, graph: Graph) -> list[tuple[Model, Content]]:
    """Every model of ``graph`` with the types suggestions read: its active version's, else, for a model never
    published, its draft's."""
    found = []
    for model in await list_models(session, graph):
        version = await active_version(session, model) or await draft_version(session, model)
        if version is not None:
            found.append((model, await version_view(session, version)))
    return found


@feature(SUGGEST_ANCHORS)
async def suggest_anchors(
    session: AsyncSession, graph: Graph, connector: Guarded, *, model: str | None = None
) -> list[Suggestion]:
    """Key property pairs in two models whose sampled values overlap by at least half the smaller side; with
    ``model``, only the pairs with one side in it.

    A model never published is read by its draft's types. A pair already joined by an anchor is left out; a
    relationship stitch between them does not count.
    """
    models = await _suggestable(session, graph)
    if model is not None and not any(m.name == model for m, _ in models):
        raise NotFound(f"{graph.name} has no model named {model!r}.")
    keyed = [(m, t, key) for m, content in models for t in content.node_types for key in t.properties if key.key]
    values = {
        (m.id, t.key): {_key(v, StitchMatch.EXACT) for v in await connector.distinct_values(t.db_label, key.db_key)}
        for m, t, key in keyed
    }
    declared = {
        (s.from_type_key, s.to_type_key)
        for s in await session.scalars(
            select(Stitch).where(Stitch.graph_id == graph.id, Stitch.kind == StitchKind.ANCHOR)
        )
    }
    found: list[Suggestion] = []
    for i, (m1, t1, k1) in enumerate(keyed):
        for m2, t2, k2 in keyed[i + 1 :]:
            if m1.id == m2.id or {(t1.key, t2.key), (t2.key, t1.key)} & declared:
                continue
            if model is not None and model not in (m1.name, m2.name):
                continue
            left, right = values[(m1.id, t1.key)], values[(m2.id, t2.key)]
            matched = len(left & right)
            if left and right and matched * 2 >= min(len(left), len(right)):
                found.append(
                    Suggestion(
                        from_model=m1.name,
                        from_type=t1.name,
                        from_property=k1.name,
                        to_model=m2.name,
                        to_type=t2.name,
                        to_property=k2.name,
                        matched=matched,
                        from_sampled=len(left),
                        to_sampled=len(right),
                    )
                )
    return found


async def _count(session: AsyncSession, stitch: Stitch, connector: Guarded) -> None:
    """Count what ``stitch`` crosses in the database and store it with the time; a database that does not answer,
    or an end its model's active version no longer has, leaves the last count. A relationship counts its edges of
    its type between the two labels; an anchor counts the from side's nodes whose ``from_property`` value some
    to-side node holds as ``to_property``, under its ``match``."""
    if stitch.kind is StitchKind.RELATIONSHIP and not stitch.type:
        return
    ends: list[NodeTypeShape] = []
    for model_id, key in ((stitch.from_model_id, stitch.from_type_key), (stitch.to_model_id, stitch.to_type_key)):
        model = await session.get(Model, model_id)
        version = await active_version(session, model) if model else None
        found = None
        if version is not None:
            found = next((t for t in (await version_content(session, version)).node_types if t.key == key), None)
        if found is None:
            return
        ends.append(found)
    source, target = ends
    try:
        if stitch.kind is StitchKind.RELATIONSHIP and stitch.type:
            stitch.crossings = await connector.count_edge_type(stitch.type, source.db_label, target.db_label)
        else:
            from_key = next((p.db_key for p in source.properties if p.name == stitch.from_property), None)
            to_key = next((p.db_key for p in target.properties if p.name == stitch.to_property), None)
            if from_key is None or to_key is None:
                return
            stitch.crossings = await connector.count_anchor_matches(
                source.db_label,
                from_key,
                target.db_label,
                to_key,
                case_insensitive=stitch.match is StitchMatch.CASE_INSENSITIVE,
            )
    except InvanaError as error:
        log.warning("stitch_count_failed", stitch=str(stitch.id), error=error.detail)
        return
    stitch.counted_at = utcnow()


async def recount_stitches(session: AsyncSession, graph: Graph, connector: Guarded) -> None:
    """Count again every active stitch of ``graph``; after a load or a publish."""
    for stitch in await session.scalars(
        select(Stitch).where(Stitch.graph_id == graph.id, Stitch.state == StitchState.ACTIVE)
    ):
        await _count(session, stitch, connector)
    await session.flush()
