"""``ModelStore`` functions: models, their versions, and edits to a draft.

Only a draft changes. Starting one copies the active version's types with their
lineage keys, so a diff against the active version shows exactly what was
staged; each edit stores that diff's count and the time on the draft (``changes``,
``edited_at``). Edge type ends and a node type's parent (``extends``) are given by
node type **name** on the way in (what a person or an assistant writes) and
stored by key. Each edit names its ``actor`` and writes its draft changes
(``changes.record_edits``) with it. Every function takes the caller's session
and leaves committing to it::

    model = await create_model(session, graph, name="AirRoutes")       # with an empty draft, v1
    await add_node_type(session, model, NodeTypeIn(name="airport", properties=[...]), actor=caller)
    content = await version_content(session, await draft_version(session, model))
"""

import re
import uuid
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.core.db import utcnow
from invana.backend.core.errors import Conflict, NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.actors import Caller
from invana.backend.ontology.errors import VersionNotDraft
from invana.backend.ontology.models.base import (
    NAME,
    Content,
    EdgeType,
    EdgeTypeShape,
    Geo,
    Model,
    ModelVersion,
    NodeType,
    NodeTypeShape,
    Property,
    Status,
    Tags,
    VersionState,
    dump_properties,
)
from invana.backend.ontology.models.changes import ChangeOp, record_edits, record_import
from invana.backend.ontology.models.diff import diff
from invana.backend.ontology.models.hierarchy import flatten


class NodeTypeIn(BaseModel):
    """A node type to add to a draft."""

    name: str = Field(pattern=NAME)
    label: str | None = None
    description: str = ""
    iri: str | None = None
    extends: str | None = None  # the parent node type's name
    abstract: bool = False
    geo: Geo | None = None  # the properties that place a node on a map
    status: Status = Status.APPROVED
    tags: Tags = []
    properties: list[Property] = []


class NodeTypePatch(BaseModel):
    """What to change on a draft's node type; a field left out stays."""

    name: str | None = Field(default=None, pattern=NAME)
    label: str | None = None
    description: str | None = None
    iri: str | None = None
    extends: str | None = None  # the parent's name; null clears it
    abstract: bool | None = None
    geo: Geo | None = None  # null clears it
    status: Status | None = None
    tags: Tags | None = None
    properties: list[Property] | None = None


class EdgeTypeIn(BaseModel):
    """An edge type to add to a draft, its ends by node type name."""

    name: str = Field(pattern=NAME)
    type: str | None = None
    source: str
    target: str
    description: str = ""
    iri: str | None = None
    status: Status = Status.APPROVED
    tags: Tags = []
    properties: list[Property] = []


class EdgeTypePatch(BaseModel):
    """What to change on a draft's edge type; a field left out stays."""

    name: str | None = Field(default=None, pattern=NAME)
    type: str | None = None
    source: str | None = None
    target: str | None = None
    description: str | None = None
    iri: str | None = None
    status: Status | None = None
    tags: Tags | None = None
    properties: list[Property] | None = None


class ModelDraft(BaseModel):
    """A whole model as data: what an import, a starter or the data drafts."""

    name: str = Field(pattern=NAME)
    description: str = ""
    node_types: list[NodeTypeIn] = []
    edge_types: list[EdgeTypeIn] = []


# ── models ──────────────────────────────────────────────────────────────────


async def _flush(session: AsyncSession, message: str) -> None:
    try:
        await session.flush()
    except IntegrityError as error:
        raise Conflict(message) from error


def check_model_name(name: str) -> None:
    """Refuse a model name that is not an identifier, in words a person can act on."""
    if not re.fullmatch(NAME, name):
        raise ValidationFailed(
            f"{name!r} is not a model name: use up to 63 letters, digits or '_', "
            "starting with a letter or '_' (AirRoutes, fleet_v2)."
        )


HUES = range(1, 9)  # the theme's categorical ramp


async def _free_hue(session: AsyncSession, graph: Graph) -> int:
    """The slot no model of ``graph`` holds, else the one fewest hold; the lowest of those."""
    held = list(await session.scalars(select(Model.hue).where(Model.graph_id == graph.id)))
    return min(HUES, key=lambda slot: (held.count(slot), slot))


async def create_model(
    session: AsyncSession,
    graph: Graph,
    *,
    name: str,
    description: str = "",
    created_by: uuid.UUID | None = None,
    hue: int | None = None,
) -> Model:
    """Create a model in ``graph`` with an empty draft, v1, made by ``created_by``; its ``hue`` is the one given,
    else a slot of its own while one is free."""
    check_model_name(name)
    hue = hue if hue is not None else await _free_hue(session, graph)
    model = Model(graph_id=graph.id, name=name, description=description, hue=hue)
    session.add(model)
    await _flush(session, f"{graph.name} already has a model named {name!r}.")
    draft = ModelVersion(model_id=model.id, number=1, state=VersionState.DRAFT, created_by=created_by)
    session.add(draft)
    await session.flush()
    await _settle(session, model, draft)
    return model


async def create_model_from_draft(
    session: AsyncSession, graph: Graph, draft: ModelDraft, *, actor: Caller, proposal_id: uuid.UUID | None = None
) -> Model:
    """Create a model whose v1 draft holds ``draft``'s types, recorded as one ``import``; parents are linked once
    every type is in."""
    model = await create_model(session, graph, name=draft.name, description=draft.description, created_by=actor.id)
    version = await require_draft(session, model)
    for node_type in draft.node_types:
        await _add_node_type(session, version, node_type.model_copy(update={"extends": None}))
    for node_type in draft.node_types:
        if node_type.extends is not None:
            row = await _node_type(session, version, await _node_key(session, version, node_type.name))
            row.extends = await _node_key(session, version, node_type.extends)
    await session.flush()
    for edge_type in draft.edge_types:
        await _add_edge_type(session, version, edge_type)
    await _settle(session, model, version)
    await record_import(session, version, model.name, actor, proposal_id=proposal_id)
    return model


async def list_models(session: AsyncSession, graph: Graph) -> list[Model]:
    """Every model in ``graph``, by name."""
    return list(await session.scalars(select(Model).where(Model.graph_id == graph.id).order_by(Model.name)))


async def get_model(session: AsyncSession, graph: Graph, name: str) -> Model:
    """The model named ``name`` in ``graph``, or ``NotFound``."""
    model = await session.scalar(select(Model).where(Model.graph_id == graph.id, Model.name == name))
    if model is None:
        raise NotFound(f"{graph.name} has no model named {name!r}.")
    return model


async def update_model(
    session: AsyncSession,
    graph: Graph,
    name: str,
    *,
    new_name: str | None = None,
    description: str | None = None,
    hue: int | None = None,
) -> Model:
    """Rename a model, change its description or its hue; the hue is its look, outside the versions."""
    model = await get_model(session, graph, name)
    if hue is not None:
        model.hue = hue
    if new_name is not None:
        check_model_name(new_name)
        model.name = new_name
    if description is not None:
        model.description = description
    await _flush(session, f"{graph.name} already has a model named {new_name!r}.")
    return model


async def delete_model(session: AsyncSession, graph: Graph, name: str) -> Model:
    """Delete a model with every version."""
    model = await get_model(session, graph, name)
    await session.delete(model)
    return model


# ── versions ────────────────────────────────────────────────────────────────


async def list_versions(session: AsyncSession, model: Model) -> list[ModelVersion]:
    """Every version of ``model``, newest first."""
    query = select(ModelVersion).where(ModelVersion.model_id == model.id).order_by(ModelVersion.number.desc())
    return list(await session.scalars(query))


async def get_version(session: AsyncSession, model: Model, number: int) -> ModelVersion:
    """Version ``number`` of ``model``, or ``NotFound``."""
    version = await session.scalar(
        select(ModelVersion).where(ModelVersion.model_id == model.id, ModelVersion.number == number)
    )
    if version is None:
        raise NotFound(f"{model.name} has no v{number}.")
    return version


async def _in_state(session: AsyncSession, model: Model, state: VersionState) -> ModelVersion | None:
    return await session.scalar(
        select(ModelVersion).where(ModelVersion.model_id == model.id, ModelVersion.state == state)
    )


async def active_version(session: AsyncSession, model: Model) -> ModelVersion | None:
    """The version the rest of Invana reads, if one is published."""
    return await _in_state(session, model, VersionState.ACTIVE)


async def labels_in_a_model(session: AsyncSession, connection_id: uuid.UUID) -> int:
    """How many node labels the published models of the Graphs on ``connection_id`` cover."""
    label = func.coalesce(NodeType.label, NodeType.name)
    return (
        await session.scalar(
            select(func.count(func.distinct(label)))
            .join(ModelVersion, ModelVersion.id == NodeType.version_id)
            .join(Model, Model.id == ModelVersion.model_id)
            .join(Graph, Graph.id == Model.graph_id)
            .where(Graph.connection_id == connection_id, ModelVersion.state == VersionState.ACTIVE)
        )
        or 0
    )


async def draft_version(session: AsyncSession, model: Model) -> ModelVersion | None:
    """The version being edited, if there is one."""
    return await _in_state(session, model, VersionState.DRAFT)


async def require_draft(session: AsyncSession, model: Model) -> ModelVersion:
    """The draft, or ``VersionNotDraft`` when the model has none."""
    draft = await draft_version(session, model)
    if draft is None:
        raise VersionNotDraft(f"{model.name} has no draft; start one to change it.")
    return draft


async def actives(session: AsyncSession, graph: Graph) -> list[tuple[Model, Content]]:
    """Every model of ``graph`` that has an active version, with its content."""
    found = []
    for model in await list_models(session, graph):
        version = await active_version(session, model)
        if version is not None:
            found.append((model, await version_view(session, version)))
    return found


async def version_content(session: AsyncSession, version: ModelVersion) -> Content:
    """A version's node and edge types, by name, as stored: what editing and exporting read."""
    nodes = await session.scalars(select(NodeType).where(NodeType.version_id == version.id).order_by(NodeType.name))
    edges = await session.scalars(select(EdgeType).where(EdgeType.version_id == version.id).order_by(EdgeType.name))
    return Content(node_types=[n.shape() for n in nodes], edge_types=[e.shape() for e in edges])


async def version_view(session: AsyncSession, version: ModelVersion) -> Content:
    """A version as reads see it: each node type with its inherited properties."""
    return flatten(await version_content(session, version))


async def start_draft(
    session: AsyncSession, model: Model, *, source: int | None = None, created_by: uuid.UUID | None = None
) -> ModelVersion:
    """Start a draft as a copy of the active version, or of version ``source`` when named, keys kept; a model has
    one draft at most, and it stages against the active version either way."""
    if await draft_version(session, model) is not None:
        raise Conflict(f"{model.name} already has a draft.")
    copied = await get_version(session, model, source) if source is not None else await active_version(session, model)
    number = (await session.scalar(select(func.max(ModelVersion.number)).where(ModelVersion.model_id == model.id))) or 0
    draft = ModelVersion(model_id=model.id, number=number + 1, state=VersionState.DRAFT, created_by=created_by)
    session.add(draft)
    await session.flush()
    if copied is not None:
        content = await version_content(session, copied)
        for n in content.node_types:
            session.add(_node_row(draft, n))
        for e in content.edge_types:
            session.add(_edge_row(draft, e))
        await session.flush()
    await _settle(session, model, draft)
    return draft


async def discard_draft(session: AsyncSession, model: Model) -> None:
    """Delete the draft and everything staged in it."""
    await session.delete(await require_draft(session, model))
    await session.flush()


# ── editing the draft ───────────────────────────────────────────────────────


async def _settle(session: AsyncSession, model: Model, draft: ModelVersion) -> None:
    """Store on ``draft`` when it was last edited and how many changes it stages against the active version."""
    active = await active_version(session, model)
    before = await version_content(session, active) if active else None
    draft.changes = len(diff(before, await version_content(session, draft)))
    draft.edited_at = utcnow()
    await session.flush()


async def _edited(
    session: AsyncSession,
    model: Model,
    draft: ModelVersion,
    before: Content,
    actor: Caller,
    proposal_id: uuid.UUID | None,
    op: ChangeOp | None = None,
) -> None:
    """Settle the draft after an edit, and record what the edit changed and who made it."""
    await _settle(session, model, draft)
    after = await version_content(session, draft)
    await record_edits(session, draft, before, after, actor, proposal_id=proposal_id, op=op)


def _geo(geo: Geo | None) -> dict[str, Any] | None:
    """``geo`` as the column holds it; one with neither property named is none."""
    return geo.model_dump(exclude_none=True) if geo and (geo.lat or geo.lon) else None


def _node_row(version: ModelVersion, shape: NodeTypeShape) -> NodeType:
    return NodeType(
        version_id=version.id,
        key=shape.key,
        name=shape.name,
        label=shape.label,
        description=shape.description,
        iri=shape.iri,
        extends=shape.extends,
        abstract=shape.abstract,
        geo=_geo(shape.geo),
        status=shape.status,
        tags=shape.tags,
        properties=dump_properties(shape.properties),
    )


def _edge_row(version: ModelVersion, shape: EdgeTypeShape) -> EdgeType:
    return EdgeType(
        version_id=version.id,
        key=shape.key,
        name=shape.name,
        type=shape.type,
        source_key=shape.source_key,
        target_key=shape.target_key,
        description=shape.description,
        iri=shape.iri,
        status=shape.status,
        tags=shape.tags,
        properties=dump_properties(shape.properties),
    )


def _status_and_tags(row: NodeType | EdgeType, patch: NodeTypePatch | EdgeTypePatch) -> None:
    if patch.status is not None:
        row.status = patch.status
    if patch.tags is not None:
        row.tags = patch.tags


async def _node_type(session: AsyncSession, draft: ModelVersion, key: uuid.UUID) -> NodeType:
    row = await session.scalar(select(NodeType).where(NodeType.version_id == draft.id, NodeType.key == key))
    if row is None:
        raise NotFound("The draft has no such node type.")
    return row


async def _edge_type(session: AsyncSession, draft: ModelVersion, key: uuid.UUID) -> EdgeType:
    row = await session.scalar(select(EdgeType).where(EdgeType.version_id == draft.id, EdgeType.key == key))
    if row is None:
        raise NotFound("The draft has no such edge type.")
    return row


async def _node_key(session: AsyncSession, draft: ModelVersion, name: str) -> uuid.UUID:
    key = await session.scalar(select(NodeType.key).where(NodeType.version_id == draft.id, NodeType.name == name))
    if key is None:
        raise ValidationFailed(f"The draft has no node type named {name!r}.")
    return key


async def add_node_type(
    session: AsyncSession, model: Model, data: NodeTypeIn, *, actor: Caller, proposal_id: uuid.UUID | None = None
) -> NodeTypeShape:
    """Add a node type to the draft."""
    draft = await require_draft(session, model)
    before = await version_content(session, draft)
    shape = await _add_node_type(session, draft, data)
    await _edited(session, model, draft, before, actor, proposal_id)
    return shape


async def _add_node_type(session: AsyncSession, draft: ModelVersion, data: NodeTypeIn) -> NodeTypeShape:
    shape = NodeTypeShape(
        name=data.name,
        label=data.label,
        description=data.description,
        iri=data.iri,
        extends=await _node_key(session, draft, data.extends) if data.extends else None,
        abstract=data.abstract,
        geo=data.geo,
        status=data.status,
        tags=data.tags,
        properties=data.properties,
    )
    session.add(_node_row(draft, shape))
    await _flush(session, f"The draft already has a type named {data.name!r}.")
    return shape


async def update_node_type(
    session: AsyncSession,
    model: Model,
    key: uuid.UUID,
    patch: NodeTypePatch,
    *,
    actor: Caller,
    proposal_id: uuid.UUID | None = None,
    op: ChangeOp | None = None,
) -> NodeTypeShape:
    """Change a node type in the draft; ``op`` names the edit when it is not a plain change, as ``adopt``."""
    draft = await require_draft(session, model)
    before = await version_content(session, draft)
    row = await _node_type(session, draft, key)
    if patch.name is not None:
        row.name = patch.name
    if "label" in patch.model_fields_set:
        row.label = patch.label
    if patch.description is not None:
        row.description = patch.description
    if "iri" in patch.model_fields_set:
        row.iri = patch.iri
    if "extends" in patch.model_fields_set:
        row.extends = await _node_key(session, draft, patch.extends) if patch.extends else None
    if patch.abstract is not None:
        row.abstract = patch.abstract
    if "geo" in patch.model_fields_set:
        row.geo = _geo(patch.geo)
    _status_and_tags(row, patch)
    if patch.properties is not None:
        row.properties = dump_properties(patch.properties)
    await _flush(session, f"The draft already has a type named {patch.name!r}.")
    await _edited(session, model, draft, before, actor, proposal_id, op)
    return row.shape()


async def remove_node_type(
    session: AsyncSession, model: Model, key: uuid.UUID, *, actor: Caller, proposal_id: uuid.UUID | None = None
) -> None:
    """Remove a node type from the draft; refused while an edge type joins it."""
    draft = await require_draft(session, model)
    before = await version_content(session, draft)
    row = await _node_type(session, draft, key)
    joined = await session.scalars(
        select(EdgeType.name).where(
            EdgeType.version_id == draft.id, (EdgeType.source_key == key) | (EdgeType.target_key == key)
        )
    )
    names = sorted(joined)
    if names:
        raise ValidationFailed(f"{row.name} is joined by {', '.join(names)}; remove those edge types first.")
    subtypes = sorted(
        await session.scalars(select(NodeType.name).where(NodeType.version_id == draft.id, NodeType.extends == key))
    )
    if subtypes:
        raise ValidationFailed(f"{', '.join(subtypes)} extend {row.name}; give them another parent first.")
    await session.delete(row)
    await session.flush()
    await _edited(session, model, draft, before, actor, proposal_id)


async def add_edge_type(
    session: AsyncSession, model: Model, data: EdgeTypeIn, *, actor: Caller, proposal_id: uuid.UUID | None = None
) -> EdgeTypeShape:
    """Add an edge type to the draft, between two of its node types."""
    draft = await require_draft(session, model)
    before = await version_content(session, draft)
    shape = await _add_edge_type(session, draft, data)
    await _edited(session, model, draft, before, actor, proposal_id)
    return shape


async def _add_edge_type(session: AsyncSession, draft: ModelVersion, data: EdgeTypeIn) -> EdgeTypeShape:
    shape = EdgeTypeShape(
        name=data.name,
        type=data.type,
        source_key=await _node_key(session, draft, data.source),
        target_key=await _node_key(session, draft, data.target),
        description=data.description,
        iri=data.iri,
        status=data.status,
        tags=data.tags,
        properties=data.properties,
    )
    session.add(_edge_row(draft, shape))
    await _flush(session, f"The draft already has an edge type named {data.name!r}.")
    return shape


async def update_edge_type(
    session: AsyncSession,
    model: Model,
    key: uuid.UUID,
    patch: EdgeTypePatch,
    *,
    actor: Caller,
    proposal_id: uuid.UUID | None = None,
) -> EdgeTypeShape:
    """Change an edge type in the draft."""
    draft = await require_draft(session, model)
    before = await version_content(session, draft)
    row = await _edge_type(session, draft, key)
    if patch.name is not None:
        row.name = patch.name
    if "type" in patch.model_fields_set:
        row.type = patch.type
    if patch.source is not None:
        row.source_key = await _node_key(session, draft, patch.source)
    if patch.target is not None:
        row.target_key = await _node_key(session, draft, patch.target)
    if patch.description is not None:
        row.description = patch.description
    if "iri" in patch.model_fields_set:
        row.iri = patch.iri
    _status_and_tags(row, patch)
    if patch.properties is not None:
        row.properties = dump_properties(patch.properties)
    await _flush(session, f"The draft already has an edge type named {patch.name!r}.")
    await _edited(session, model, draft, before, actor, proposal_id)
    return row.shape()


async def remove_edge_type(
    session: AsyncSession, model: Model, key: uuid.UUID, *, actor: Caller, proposal_id: uuid.UUID | None = None
) -> None:
    """Remove an edge type from the draft."""
    draft = await require_draft(session, model)
    before = await version_content(session, draft)
    await session.delete(await _edge_type(session, draft, key))
    await session.flush()
    await _edited(session, model, draft, before, actor, proposal_id)
