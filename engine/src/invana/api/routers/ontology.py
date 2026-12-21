"""``/api/graphs/{graph}/…``: a Graph's models, their versions, the draft, publishing, the global model,
Worlds and QueryPlans.

Anyone signed in reads; modellers and admins build models (drafts, stitches) and
publish and repair them; admins delete models and change Worlds.
Only a draft changes, and publishing is the one step that writes to the graph
database (its indexes and constraints).
Every function here calls the ontology backend, which an assistant calls too.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import (
    AccessContextDep,
    DatabaseDep,
    RecorderDep,
    call_record,
    graph_connector,
    require_graph_connector,
)
from invana.backend.access.identity.models import Principal, User
from invana.backend.access.identity.users import Person, people
from invana.backend.access.record.recorder import AccessAction, AccessContext, AccessRecorder, EventPage
from invana.backend.connectors.sources.graph.base import IndexInfo, IndexKind
from invana.backend.core.db import utcnow
from invana.backend.core.deleting import DeleteImpact, refuse_blocked
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.graphdata.run import Acting
from invana.backend.graphs.activity import Activity, graph_activity
from invana.backend.graphs.deleting import TypeDeleteImpact, model_impact, node_type_impact, world_impact
from invana.backend.graphs.graphs import Graph, get_graph
from invana.backend.graphs.history import graph_history, history_csv
from invana.backend.ontology import conformance
from invana.backend.ontology.actors import caller_of
from invana.backend.ontology.conformance import ConformanceOut
from invana.backend.ontology.exchange import FORMATS, Format, read, write
from invana.backend.ontology.exchange.linkml import type_as_linkml
from invana.backend.ontology.exchange.rdf import Syntax
from invana.backend.ontology.exchange.report import ImportReport
from invana.backend.ontology.icons import clear_icon, model_icons, node_type_now, set_icon
from invana.backend.ontology.introspect import Drafted, Finding, adopt, draft_from_data, drafted_record, drift
from invana.backend.ontology.models.base import Content, Geo, Model, ModelVersion, Property, Status
from invana.backend.ontology.models.changes import DraftChangeOut, TypeChangeOut, type_history, version_changes
from invana.backend.ontology.models.diff import Change, diff
from invana.backend.ontology.models.hierarchy import effective
from invana.backend.ontology.models.publish import DraftCheck, check_draft, drop, publish, repair
from invana.backend.ontology.models.schema import SchemaService
from invana.backend.ontology.models.store import (
    EdgeTypeIn,
    EdgeTypePatch,
    ModelDraft,
    NodeTypeIn,
    NodeTypePatch,
    active_version,
    actives,
    add_edge_type,
    add_node_type,
    check_model_name,
    create_model,
    create_model_from_draft,
    delete_model,
    discard_draft,
    draft_version,
    get_model,
    get_version,
    list_models,
    list_versions,
    remove_edge_type,
    remove_node_type,
    require_draft,
    start_draft,
    update_edge_type,
    update_model,
    update_node_type,
    version_content,
)
from invana.backend.ontology.models.targets import TagUse, tags_in_use
from invana.backend.ontology.models.validate import suggest_geo
from invana.backend.ontology.queryplan.ir import PlanIssue, QueryPlan
from invana.backend.ontology.queryplan.log import QueryLog, RunDetail, query_log, read_run
from invana.backend.ontology.queryplan.run import Explained, PlanResult, explain_plan, run_plan
from invana.backend.ontology.queryplan.text.parse import ParseRequest, ParseResult, parse_text
from invana.backend.ontology.queryplan.usage import (
    MAX_DAYS,
    GraphUsage,
    ModelPerformance,
    ModelUsage,
    graph_usage,
    model_performance,
    model_usage,
)
from invana.backend.ontology.queryplan.validator import validate
from invana.backend.ontology.recount import recount_after_publish, recount_drift
from invana.backend.ontology.scope.fields import Candidates, field_candidates
from invana.backend.ontology.scope.reads import ExpandRow, ScopedRead, expand_counts, scoped_neighbours, scoped_nodes
from invana.backend.ontology.scope.scope import TypeFields, world_scope
from invana.backend.ontology.scope.world import (
    DEFAULT_WORLD,
    LensCounts,
    WorldIn,
    WorldPatch,
    WorldSummary,
    create_world,
    delete_world,
    get_world,
    list_worlds,
    update_world,
    world_summary,
)
from invana.backend.ontology.stitches import (
    EdgeTypeCheck,
    EdgeTypeCheckIn,
    StitchCheck,
    StitchIn,
    StitchOut,
    StitchPatch,
    Suggestion,
    check_edge_type,
    check_stitch,
    declare_stitch,
    delete_stitch,
    list_stitches,
    stitches_dropped_by,
    suggest_anchors,
    update_stitch,
)
from invana.backend.ontology.templates.base import Starter, load_starter, starters

router = APIRouter(prefix="/api/graphs/{graph}", tags=["ontology"])
log = get_logger(__name__)


# ── shapes ──────────────────────────────────────────────────────────────────


class InheritedOut(BaseModel):
    """A property a node type has from an ancestor."""

    source: str  # the ancestor's name
    property: Property


class NodeTypeOut(BaseModel):
    """A node type, with the label it maps to, its parent and what it inherits."""

    key: uuid.UUID
    name: str
    label: str  # in the database
    description: str
    iri: str | None  # the ontology class an import read it from
    extends: str | None  # the parent's name
    abstract: bool
    geo: Geo | None  # its own, else its nearest ancestor's
    geo_from: str | None  # the ancestor geo is inherited from
    geo_suggested: Geo | None  # a likely pair, when it has no geo
    status: Status
    tags: list[str]  # its own; a parent's reach it too
    properties: list[Property]
    inherited: list[InheritedOut]
    icon: str | None  # a type icon name; null draws the hexagon


class EdgeTypeOut(BaseModel):
    """An edge type, its ends by name and key, with the relationship type it maps to."""

    key: uuid.UUID
    name: str
    type: str  # in the database
    source: str
    target: str
    source_key: uuid.UUID
    target_key: uuid.UUID
    description: str
    iri: str | None  # the ontology property an import read it from
    status: Status
    tags: list[str]
    properties: list[Property]


class VersionOut(BaseModel):
    """A version without its types."""

    number: int
    state: str
    note: str
    published_at: datetime | None
    published_by: str | None  # a username
    published_by_name: str | None  # the publisher's display name, else their username
    created_by_name: str | None  # who made the version, as above; null before it was kept
    created_at: datetime


class VersionContentOut(VersionOut):
    """A version and its node and edge types."""

    node_types: list[NodeTypeOut]
    edge_types: list[EdgeTypeOut]


class ModelSummaryOut(BaseModel):
    """A model as listed."""

    id: uuid.UUID
    name: str
    description: str
    active: int | None  # the active version's number
    draft: int | None  # the draft's number
    node_types: int  # in the active version, else the draft
    edge_types: int
    fields: int  # properties across its node and edge types
    staged: int  # changes in the draft against the active version
    drift: int | None  # findings at the last drift check
    hue: int  # 1 to 8: its slot in the theme's categorical ramp
    updated_at: datetime


class ModelOut(ModelSummaryOut):
    """A model with its active version and its draft."""

    active_version: VersionContentOut | None
    draft_version: VersionContentOut | None


class ModelIn(BaseModel):
    """A new, empty model."""

    name: str
    description: str = ""
    hue: int | None = Field(default=None, ge=1, le=8)  # its colour slot; the free one when absent


class ModelPatch(BaseModel):
    """What to change on a model; a field left out stays."""

    name: str | None = None
    description: str | None = None
    hue: int | None = Field(default=None, ge=1, le=8)  # its colour slot, changed outside the versions


class TypeIconIn(BaseModel):
    """The icon a node type wears: a name from the type icon set."""

    icon: str


class TypeIconOut(BaseModel):
    """A node type's icon, by the type's lineage key."""

    key: uuid.UUID
    icon: str


class ImportIn(BaseModel):
    """A file to import as a new model."""

    format: Format
    content: str = Field(max_length=20_000_000)  # the file's text; the engine never fetches
    name: str | None = None  # the new model's name; the file's when absent
    types: list[str] | None = None  # an ontology's classes, by name or IRI; absent: every one; empty: list them only
    dry_run: bool = False  # answer the draft and the report, create nothing


class ImportOut(BaseModel):
    """What an import read, and the model it created; no model on a dry run."""

    model: ModelOut | None
    draft: ModelDraft
    report: ImportReport


class PublishIn(BaseModel):
    """How to publish the draft."""

    note: str = Field(min_length=1, pattern=r"\S")  # why this version; required, kept on it and in History


class FromDataIn(BaseModel):
    """The new model's name and the labels to draft it from."""

    name: str
    labels: list[str]


class FromDataOut(BaseModel):
    """The model drafted from the data, and its drafted record: what was read and why each choice was made."""

    model: ModelOut
    drafted: Drafted


class DriftOut(BaseModel):
    """Every mismatch between the Graph's active versions and its database, as of ``checked_at``."""

    checked_at: datetime
    findings: list[Finding]


class RepairOut(BaseModel):
    """The indexes and constraints a repair created."""

    created: list[IndexInfo]


class DropIn(BaseModel):
    """One index or constraint to drop, by the database's own name."""

    name: str


class AdoptIn(BaseModel):
    """An index the database holds, to declare in the draft."""

    label: str
    keys: tuple[str, ...]
    kind: IndexKind


class UndeclaredLabel(BaseModel):
    """A label with nodes that no active model declares."""

    label: str
    count: int  # its nodes


class GlobalModelOut(BaseModel):
    """Every model's active version and the active stitches, for the global model board."""

    models: list[ModelOut]
    stitches: list[StitchOut]
    undeclared: list[UndeclaredLabel] | None = None  # as the last drift check found them; null before the first
    undeclared_checked_at: datetime | None = None


class WorldOut(WorldSummary):
    """A World with its Lens: the global model as the World sees it, the counts, and what each type is filtered on.

    The default World is answered too, as it reads: every active model, nothing hidden or filtered; it is not stored,
    so it has no ``id`` or ``updated_at``.
    """

    id: uuid.UUID | None  # null for the default World
    updated_at: datetime | None  # null for the default World

    lens: GlobalModelOut
    counts: LensCounts
    filters: list[TypeFields]  # every type it sees, with the property each filter reads
    broken: list[str]  # Model.type.property fields whose property is gone; the World refuses reads until re-picked


class WorldsOut(BaseModel):
    """The Graph's stored Worlds, by name; the default World is not listed."""

    worlds: list[WorldSummary]


# ── helpers ─────────────────────────────────────────────────────────────────


def _content_out(content: Content, icons: dict[uuid.UUID, str]) -> tuple[list[NodeTypeOut], list[EdgeTypeOut]]:
    """A version's types as answered; ``icons`` are the model's, by node type key."""
    names = {t.key: t.name for t in content.node_types}
    types = effective(content)
    nodes = [
        NodeTypeOut(
            key=t.key,
            name=t.name,
            label=t.db_label,
            description=t.description,
            iri=t.iri,
            extends=names.get(t.extends) if t.extends else None,
            abstract=t.abstract,
            geo=types[t.key].geo,
            geo_from=types[t.key].geo_from,
            geo_suggested=suggest_geo(types[t.key].properties) if types[t.key].geo is None else None,
            status=t.status,
            tags=t.tags,
            properties=t.properties,
            inherited=[InheritedOut(source=i.source, property=i.property) for i in types[t.key].inherited],
            icon=icons.get(t.key),
        )
        for t in content.node_types
    ]
    edges = [
        EdgeTypeOut(
            key=e.key,
            name=e.name,
            type=e.db_type,
            source=names.get(e.source_key, "?"),
            target=names.get(e.target_key, "?"),
            source_key=e.source_key,
            target_key=e.target_key,
            description=e.description,
            iri=e.iri,
            status=e.status,
            tags=e.tags,
            properties=e.properties,
        )
        for e in content.edge_types
    ]
    return nodes, edges


async def _username(session: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    user = await session.get(User, user_id) if user_id else None
    return user.username if user else None


async def _display_name(session: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    """A user as people read them: the display name, else the username."""
    user = await session.get(User, user_id) if user_id else None
    return (user.display_name or user.username) if user else None


async def _version_out(session: AsyncSession, version: ModelVersion) -> VersionOut:
    return VersionOut(
        number=version.number,
        state=version.state.value,
        note=version.note,
        published_at=version.published_at,
        published_by=await _username(session, version.published_by),
        published_by_name=await _display_name(session, version.published_by),
        created_by_name=await _display_name(session, version.created_by),
        created_at=version.created_at,
    )


async def _version_content_out(session: AsyncSession, version: ModelVersion) -> VersionContentOut:
    nodes, edges = _content_out(await version_content(session, version), await model_icons(session, version.model_id))
    return VersionContentOut(**(await _version_out(session, version)).model_dump(), node_types=nodes, edge_types=edges)


async def _model_out(session: AsyncSession, model: Model) -> ModelOut:
    active, draft = await active_version(session, model), await draft_version(session, model)
    active_content = await version_content(session, active) if active else None
    draft_content = await version_content(session, draft) if draft else None
    shown = active_content or draft_content or Content()
    return ModelOut(
        id=model.id,
        name=model.name,
        description=model.description,
        active=active.number if active else None,
        draft=draft.number if draft else None,
        node_types=len(shown.node_types),
        edge_types=len(shown.edge_types),
        fields=sum(len(t.properties) for t in [*shown.node_types, *shown.edge_types]),
        staged=len(diff(active_content, draft_content)) if draft_content else 0,
        drift=model.drift,
        hue=model.hue,
        updated_at=model.updated_at,
        active_version=await _version_content_out(session, active) if active else None,
        draft_version=await _version_content_out(session, draft) if draft else None,
    )


async def _summary(session: AsyncSession, model: Model) -> ModelSummaryOut:
    full = await _model_out(session, model)
    return ModelSummaryOut(**full.model_dump(exclude={"active_version", "draft_version"}))


# ── models ──────────────────────────────────────────────────────────────────


@router.get("/models")
async def models(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> list[ModelSummaryOut]:
    """Every model in the Graph, by name."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return [await _summary(session, m) for m in await list_models(session, g)]


async def _created(
    session: AsyncSession,
    recorder: AccessRecorder,
    context: AccessContext,
    principal: Principal,
    g: Graph,
    m: Model,
    how: str,
) -> None:
    await _record_change(
        session, recorder, context, principal, g, AccessAction.MODEL_CREATED, {"model": m.name, "how": how}, m
    )


@router.post("/models", status_code=status.HTTP_201_CREATED)
async def create(
    graph: str,
    body: ModelIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ModelOut:
    """Create an empty model; its v1 is a draft."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        model = await create_model(
            session, g, name=body.name, description=body.description, created_by=principal.user_id, hue=body.hue
        )
        await _created(session, recorder, context, principal, g, model, "blank")
        await session.refresh(model)
        return await _model_out(session, model)


@router.post("/models/import", status_code=status.HTTP_201_CREATED)
async def import_model(
    graph: str,
    body: ImportIn,
    response: Response,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ImportOut:
    """Create a model from a file; its v1 is a draft holding what the file declares. A dry run creates nothing."""
    draft, report = read(body.format, body.content, body.types)
    if body.name:
        check_model_name(body.name)
        draft = draft.model_copy(update={"name": body.name})
    if body.dry_run:
        response.status_code = status.HTTP_200_OK
        return ImportOut(model=None, draft=draft, report=report)
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        model = await create_model_from_draft(session, g, draft, actor=caller_of(principal))
        await _created(session, recorder, context, principal, g, model, body.format.value)
        await session.refresh(model)
        return ImportOut(model=await _model_out(session, model), draft=draft, report=report)


@router.get("/starters")
async def list_starters(graph: str, principal: CurrentPrincipal) -> list[Starter]:
    """The models that ship with Invana."""
    return starters()


@router.post("/models/from-starter/{name}", status_code=status.HTTP_201_CREATED)
async def from_starter(
    graph: str,
    name: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ModelOut:
    """Copy a starter into the Graph as a new model whose v1 is a draft."""
    draft = load_starter(name)
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        model = await create_model_from_draft(session, g, draft, actor=caller_of(principal))
        await _created(session, recorder, context, principal, g, model, f"starter {name}")
        await session.refresh(model)
        return await _model_out(session, model)


@router.post("/models/draft-from-data", status_code=status.HTTP_201_CREATED)
async def from_data(
    graph: str,
    body: FromDataIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> FromDataOut:
    """Draft a new model from the picked labels and the relationship types joining them; each choice says why."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        model, drafted = await draft_from_data(
            session,
            g,
            await require_graph_connector(request, session, g, principal),
            name=body.name,
            labels=body.labels,
            actor=caller_of(principal),
        )
        await _created(session, recorder, context, principal, g, model, "from the data")
        await session.refresh(model)
        return FromDataOut(model=await _model_out(session, model), drafted=drafted)


@router.get("/models/{model}")
async def model(graph: str, model: str, principal: CurrentPrincipal, database: DatabaseDep) -> ModelOut:
    """A model with its active version and its draft."""
    async with database.session() as session:
        return await _model_out(
            session, await get_model(session, await get_graph(session, graph, principal.user_id), model)
        )


@router.patch("/models/{model}")
async def update(
    graph: str,
    model: str,
    body: ModelPatch,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ModelOut:
    """Rename a model, change its description, or change its colour (recorded, outside the versions)."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        before = (await get_model(session, g, model)).hue
        changed = await update_model(session, g, model, new_name=body.name, description=body.description, hue=body.hue)
        if changed.hue != before:
            detail = {"model": changed.name, "before": before, "after": changed.hue}
            await _record_change(
                session, recorder, context, principal, g, AccessAction.MODEL_HUE_CHANGED, detail, changed
            )
        await session.refresh(changed)
        return await _model_out(session, changed)


@router.get("/models/{model}/delete-impact")
async def model_delete_impact(
    graph: str, model: str, principal: CurrentPrincipal, database: DatabaseDep
) -> DeleteImpact:
    """What deleting the model would take and the Worlds that stop it; nothing changes."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await model_impact(session, g, await get_model(session, g, model))


@router.delete("/models/{model}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(
    graph: str,
    model: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Delete a model with every version, its stitches and loads; refused while a World sees it.

    Its event keeps what it was: the last active version, else the draft, as LinkML.
    """
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        refuse_blocked(await model_impact(session, g, m), f"The model {model}")
        kept = await active_version(session, m) or await draft_version(session, m)
        snapshot = (
            {
                "version": kept.number,
                "linkml": write(Format.LINKML, m.name, m.description, await version_content(session, kept)),
            }
            if kept is not None
            else {}
        )
        versions = len(await list_versions(session, m))
        await delete_model(session, g, model)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.MODEL_DELETED,
            {"model": model, "versions": versions, **snapshot},
        )


@router.get("/models/{model}/export")
async def export(
    graph: str,
    model: str,
    fmt: Annotated[Format, Query(alias="format")],
    principal: CurrentPrincipal,
    database: DatabaseDep,
    version: int | None = None,
    syntax: Syntax = Syntax.TURTLE,
    type: str | None = None,
) -> Response:
    """A version as a file in ``format``: the one asked for, else the active one, else the draft; ``type`` narrows
    LinkML to one node or edge type, as a type's page shows it."""
    if type is not None and fmt is not Format.LINKML:
        raise ValidationFailed("Only LinkML exports one type.")
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        chosen = (
            await get_version(session, m, version)
            if version is not None
            else (await active_version(session, m) or await draft_version(session, m))
        )
        if chosen is None:
            raise NotFound(f"{m.name} has no version.")
        content = await version_content(session, chosen)
        if type is None:
            text = write(fmt, m.name, m.description, content, syntax)
        else:
            one = type_as_linkml(m.name, m.description, content, type)
            if one is None:
                raise NotFound(f"{m.name} v{chosen.number} has no type {type}.")
            text = one
    exchange = FORMATS[fmt]
    filename = exchange.filename(m.name if type is None else f"{m.name}-{type}", chosen.number, syntax)
    return Response(
        text,
        media_type=exchange.media_type(syntax),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── versions ────────────────────────────────────────────────────────────────


@router.get("/models/{model}/drafted")
async def drafted(graph: str, model: str, principal: CurrentPrincipal, database: DatabaseDep) -> Drafted:
    """What drafting the model from the data read and chose, kept on its v1 after it is published."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        return await drafted_record(session, m)


@router.get("/models/{model}/versions")
async def versions(graph: str, model: str, principal: CurrentPrincipal, database: DatabaseDep) -> list[VersionOut]:
    """Every version, newest first."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        return [await _version_out(session, v) for v in await list_versions(session, m)]


@router.get("/models/{model}/versions/{number}")
async def version(
    graph: str, model: str, number: int, principal: CurrentPrincipal, database: DatabaseDep
) -> VersionContentOut:
    """One version with its types."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        return await _version_content_out(session, await get_version(session, m, number))


@router.get("/models/{model}/versions/{number}/diff")
async def version_diff(
    graph: str, model: str, number: int, principal: CurrentPrincipal, database: DatabaseDep, against: int | None = None
) -> list[Change]:
    """What changed from ``against`` (default: the version before) to ``number``."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        newer = await version_content(session, await get_version(session, m, number))
        base = against if against is not None else number - 1
        older = await version_content(session, await get_version(session, m, base)) if base >= 1 else None
        return diff(older, newer)


@router.get("/models/{model}/versions/{number}/changes")
async def version_edits(
    graph: str, model: str, number: int, principal: CurrentPrincipal, database: DatabaseDep
) -> list[DraftChangeOut]:
    """The version's edits, oldest first, each with who made it; the draft's are what a publish would make."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        return await version_changes(session, await get_version(session, m, number))


@router.get("/models/{model}/types/{key}/history")
async def type_edits(
    graph: str, model: str, key: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep
) -> list[TypeChangeOut]:
    """A type's edits across the model's versions, newest first, each with its version and when it was published."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        return await type_history(session, m, key)


@router.put("/models/{model}/types/{key}/icon")
async def put_type_icon(
    graph: str,
    model: str,
    key: uuid.UUID,
    body: TypeIconIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> TypeIconOut:
    """Set a node type's icon. It is kept outside the draft and every version: it applies at once."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        before, after = await set_icon(session, m, key, body.icon, principal.user_id)
        if before != after:
            await _record_icon(session, recorder, context, principal, g, m, key, before, after)
        return TypeIconOut(key=key, icon=after)


@router.delete("/models/{model}/types/{key}/icon", status_code=status.HTTP_204_NO_CONTENT)
async def delete_type_icon(
    graph: str,
    model: str,
    key: uuid.UUID,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Clear a node type's icon, so it draws the hexagon."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        before = await clear_icon(session, m, key)
        if before is not None:
            await _record_icon(session, recorder, context, principal, g, m, key, before, None)


async def _record_icon(
    session: AsyncSession,
    recorder: AccessRecorder,
    context: AccessContext,
    principal: Principal,
    graph: Graph,
    model: Model,
    key: uuid.UUID,
    before: str | None,
    after: str | None,
) -> None:
    """Record an icon set or cleared, naming the type as the model reads it now."""
    node = await node_type_now(session, model, key)
    detail = {"model": model.name, "type": node.name, "before": before, "after": after}
    await _record_change(session, recorder, context, principal, graph, AccessAction.TYPE_ICON_CHANGED, detail, model)


# ── the draft ───────────────────────────────────────────────────────────────


@router.post("/models/{model}/draft", status_code=status.HTTP_201_CREATED)
async def draft(
    graph: str,
    model: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
    source: Annotated[
        int | None, Query(alias="from", description="a version number to copy in place of the active")
    ] = None,
) -> ModelOut:
    """Start a draft as a copy of the active version, or of version ``from``; it stages against the active either
    way."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        started = await start_draft(session, m, source=source, created_by=principal.user_id)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.DRAFT_STARTED,
            {"model": model, "number": started.number},
            m,
        )
        return await _model_out(session, m)


@router.delete("/models/{model}/draft", status_code=status.HTTP_204_NO_CONTENT)
async def discard(
    graph: str,
    model: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Discard the draft and everything staged in it; its event keeps the changes, since the draft's rows go."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        gone = await require_draft(session, m)
        active = await active_version(session, m)
        changes = diff(await version_content(session, active) if active else None, await version_content(session, gone))
        await discard_draft(session, m)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.DRAFT_DISCARDED,
            {"model": model, "number": gone.number, "changes": [{"op": c.kind, "target": c.where} for c in changes]},
            m,
        )


@router.get("/models/{model}/draft/node-types/{key}/delete-impact")
async def node_delete_impact(
    graph: str, model: str, key: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> TypeDeleteImpact:
    """What goes with a node type deleted from the draft: the draft's edge types joining it, its key and rules, the
    Worlds that hide or filter it, and its records as the model's counts read them; nothing changes."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        state = request.app.state
        acting = Acting(session, state.connector_pool, principal, state.settings, call_record(request))
        return await node_type_impact(acting, g, m, key)


@router.post("/models/{model}/draft/node-types", status_code=status.HTTP_201_CREATED)
async def add_node(
    graph: str, model: str, body: NodeTypeIn, principal: CurrentPrincipal, database: DatabaseDep
) -> ModelOut:
    """Add a node type to the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        await add_node_type(session, m, body, actor=caller_of(principal))
        return await _model_out(session, m)


@router.patch("/models/{model}/draft/node-types/{key}")
async def change_node(
    graph: str, model: str, key: uuid.UUID, body: NodeTypePatch, principal: CurrentPrincipal, database: DatabaseDep
) -> ModelOut:
    """Change a node type in the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        await update_node_type(session, m, key, body, actor=caller_of(principal))
        return await _model_out(session, m)


@router.delete("/models/{model}/draft/node-types/{key}")
async def remove_node(
    graph: str, model: str, key: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep
) -> ModelOut:
    """Remove a node type from the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        await remove_node_type(session, m, key, actor=caller_of(principal))
        return await _model_out(session, m)


@router.post("/models/{model}/draft/edge-types", status_code=status.HTTP_201_CREATED)
async def add_edge(
    graph: str, model: str, body: EdgeTypeIn, principal: CurrentPrincipal, database: DatabaseDep
) -> ModelOut:
    """Add an edge type to the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        await add_edge_type(session, m, body, actor=caller_of(principal))
        return await _model_out(session, m)


@router.patch("/models/{model}/draft/edge-types/{key}")
async def change_edge(
    graph: str, model: str, key: uuid.UUID, body: EdgeTypePatch, principal: CurrentPrincipal, database: DatabaseDep
) -> ModelOut:
    """Change an edge type in the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        await update_edge_type(session, m, key, body, actor=caller_of(principal))
        return await _model_out(session, m)


@router.delete("/models/{model}/draft/edge-types/{key}")
async def remove_edge(
    graph: str, model: str, key: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep
) -> ModelOut:
    """Remove an edge type from the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        await remove_edge_type(session, m, key, actor=caller_of(principal))
        return await _model_out(session, m)


@router.post("/models/{model}/draft/edge-types/check")
async def edge_type_check(
    graph: str, model: str, body: EdgeTypeCheckIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> EdgeTypeCheck:
    """Whether the data has an edge type between two of the model's node types, before it is added."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        return await check_edge_type(session, m, await require_graph_connector(request, session, g, principal), body)


@router.get("/models/{model}/draft/check")
async def check(
    graph: str, model: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> DraftCheck:
    """The draft's staged changes, its issues and the database changes publishing would make."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await check_draft(
            session,
            await get_model(session, g, model),
            await graph_connector(request, session, g, principal),
            _schema(request),
        )


@router.post("/models/{model}/publish")
async def publish_draft(
    graph: str,
    model: str,
    body: PublishIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ModelOut:
    """Publish the draft: create its indexes and constraints, then make it active; written to History with its note."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        connector = await graph_connector(request, session, g, principal)
        pending = await require_draft(session, m)
        active = await active_version(session, m)
        content = await version_content(session, pending)
        changes = diff(await version_content(session, active) if active else None, content)
        dropped = await stitches_dropped_by(session, m, content)
        await publish(
            session,
            m,
            connector,
            note=body.note,
            publisher_id=principal.user_id,
            schema=_schema(request),
        )
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.MODEL_PUBLISHED,
            {"model": model, "number": pending.number, "note": body.note, "changes": len(changes)},
            m,
        )
        for stitch in dropped:
            await _record_change(
                session,
                recorder,
                context,
                principal,
                g,
                AccessAction.STITCH_REMOVED,
                {"stitch": str(stitch.id), "before": _dump(stitch), "after": None, "by_publish": model},
            )
        await recount_after_publish(session, g, connector, _schema(request))
        return await _model_out(session, m)


# ── drift ───────────────────────────────────────────────────────────────────


def _schema(request: Request) -> SchemaService:
    """The schema seam: Invana's own manages nothing; the enterprise edition replaces it."""
    return request.app.state.services.schema


@router.get("/conformance")
async def conformance_counts(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> ConformanceOut:
    """The stored counts per type and rule, the most broken first, and the Graph's total."""
    async with database.session() as session:
        return await conformance.conformance(session, await get_graph(session, graph, principal.user_id))


@router.post("/conformance")
async def conformance_check(
    graph: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ConformanceOut:
    """Count again every rule of the active versions against the database, and answer the counts."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        await conformance.check(session, g, await require_graph_connector(request, session, g, principal))
        return await conformance.conformance(session, g)


@router.get("/database")
async def database_drift(graph: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> DriftOut:
    """Run drift: every mismatch between the active versions and the database. The counts are stored."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        findings = await drift(
            session, g, await require_graph_connector(request, session, g, principal), _schema(request)
        )
        return DriftOut(checked_at=g.drift_checked_at or utcnow(), findings=findings)


# ── history ─────────────────────────────────────────────────────────────────


class HistoryEventOut(BaseModel):
    """One change to a Graph: what happened, who did it, and what it names in its detail."""

    id: uuid.UUID
    occurred_at: datetime
    action: AccessAction
    username: str | None  # the person; for an API key, its owner; null when the user is gone
    name: str | None  # that person's display name; null when the user is gone
    via: str | None  # password · access_token · api_key …
    status: int  # 409 for an assistant step that went stale
    detail: dict[str, Any]


class HistoryOut(BaseModel):
    """One page of the Graph's history, newest first; pass ``until`` back to keep later pages where they were."""

    events: list[HistoryEventOut]
    total: int
    until: uuid.UUID | None


def _history_out(page: EventPage, who: dict[uuid.UUID, Person]) -> HistoryOut:
    """``page`` as the API answers it, each change naming its person from ``who`` (by ``user_id``)."""
    return HistoryOut(
        events=[
            HistoryEventOut(
                id=e.id,
                occurred_at=e.occurred_at,
                action=e.action,
                username=e.username or (who[e.user_id].username if e.user_id in who else None),
                name=who[e.user_id].name if e.user_id in who else None,
                via=e.via,
                status=e.status,
                detail=e.detail,
            )
            for e in page.events
        ],
        total=page.total,
        until=page.until,
    )


@router.get("/history")
async def history(
    graph: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    action: Annotated[list[AccessAction] | None, Query()] = None,
    model: str | None = None,
    until: uuid.UUID | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> HistoryOut:
    """The Graph's changes, newest first, a page at a time; ``model`` names one model's."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        page = await graph_history(
            session, g, actions=action or (), model=model, until=until, offset=offset, limit=limit
        )
        who = await people(session, (e.user_id for e in page.events))
    return _history_out(page, who)


@router.get("/history.csv")
async def history_export(
    graph: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    action: Annotated[list[AccessAction] | None, Query()] = None,
    model: str | None = None,
) -> Response:
    """Every change that matches the filters of ``…/history``, as a CSV file."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        text = await history_csv(session, g, actions=action or (), model=model)
    return Response(
        text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{g.name}-history.csv"'},
    )


# ── activity ────────────────────────────────────────────────────────────────


@router.get("/activity")
async def activity(
    graph: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    days: Annotated[int, Query(ge=7, le=730)] = 371,
    model: str | None = None,
) -> Activity:
    """The Graph's days, or one model's, oldest first; a day with nothing is zeros. 371 days is 53 weeks."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model) if model else None
        return await graph_activity(session, g, model=m, days=days)


@router.post("/models/{model}/repair")
async def repair_model(
    graph: str,
    model: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> RepairOut:
    """Create the indexes and constraints the active version declares and the database lacks; no new version."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        connector = await require_graph_connector(request, session, g, principal)
        created = await repair(session, m, connector, _schema(request))
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.MODEL_REPAIRED,
            {"model": model, "created": [i.default_name() for i in created]},
            m,
        )
        await recount_drift(session, g, connector, _schema(request))
    return RepairOut(created=created)


@router.post("/models/{model}/drop")
async def drop_index(
    graph: str,
    model: str,
    body: DropIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> IndexInfo:
    """Drop one index or constraint on one of the model's labels, by its name; refused unless the schema is managed."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        m = await get_model(session, g, model)
        connector = await require_graph_connector(request, session, g, principal)
        dropped = await drop(session, m, connector, body.name, _schema(request))
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.INDEX_DROPPED,
            {"model": model, "dropped": body.name},
            m,
        )
        await recount_drift(session, g, connector, _schema(request))
    return dropped


@router.post("/models/{model}/draft/adopt")
async def adopt_index(
    graph: str, model: str, body: AdoptIn, principal: CurrentPrincipal, database: DatabaseDep
) -> ModelOut:
    """Declare an index the database holds in the draft, started if there is none; the database does not change."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph, principal.user_id), model)
        await adopt(session, m, IndexInfo(label=body.label, keys=body.keys, kind=body.kind), caller_of(principal))
        return await _model_out(session, m)


# ── the global model ────────────────────────────────────────────────────────


@router.get("/global-model")
async def global_model(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> GlobalModelOut:
    """Every model with its active version and draft, for the board."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return GlobalModelOut(
            models=[await _model_out(session, m) for m in await list_models(session, g)],
            stitches=await list_stitches(session, g),
            undeclared=None if g.undeclared is None else [UndeclaredLabel(**u) for u in g.undeclared],
            undeclared_checked_at=g.drift_checked_at if g.undeclared is not None else None,
        )


# ── stitches ────────────────────────────────────────────────────────────────


@router.get("/stitches")
async def stitches(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> list[StitchOut]:
    """Every stitch in the Graph, active and removed."""
    async with database.session() as session:
        return await list_stitches(session, await get_graph(session, graph, principal.user_id))


@router.post("/stitches/check")
async def stitch_check(
    graph: str, body: StitchIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> StitchCheck:
    """What a stitch would join: matching values for an anchor, whether the data holds a relationship."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await check_stitch(session, g, await require_graph_connector(request, session, g, principal), body)


@router.get("/stitches/suggestions")
async def stitch_suggestions(
    graph: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep, model: str | None = None
) -> list[Suggestion]:
    """Anchors the data suggests: key properties in two models whose sampled values overlap; ``model`` keeps the
    ones with a side in it. A model never published is read by its draft's types."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        connector = await require_graph_connector(request, session, g, principal)
        return await suggest_anchors(session, g, connector, model=model)


@router.post("/stitches", status_code=status.HTTP_201_CREATED)
async def declare(
    graph: str,
    body: StitchIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> StitchOut:
    """Declare a stitch; it is active at once."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        connector = await require_graph_connector(request, session, g, principal)
        out = await declare_stitch(session, g, connector, body, created_by=principal.user_id)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.STITCH_DECLARED,
            {"stitch": str(out.id), "before": None, "after": _dump(out)},
        )
        return out


async def _stitch(session: AsyncSession, graph: Graph, stitch_id: uuid.UUID) -> StitchOut | None:
    return next((s for s in await list_stitches(session, graph) if s.id == stitch_id), None)


@router.patch("/stitches/{stitch_id}")
async def change_stitch(
    graph: str,
    stitch_id: uuid.UUID,
    body: StitchPatch,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> StitchOut:
    """Rename a relationship stitch, or change whether queries may cross it."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        before = await _stitch(session, g, stitch_id)
        out = await update_stitch(session, g, stitch_id, body)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.STITCH_CHANGED,
            {"stitch": str(stitch_id), "before": _dump(before), "after": _dump(out)},
        )
        return out


@router.delete("/stitches/{stitch_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_stitch(
    graph: str,
    stitch_id: uuid.UUID,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Delete a stitch."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        before = await _stitch(session, g, stitch_id)
        await delete_stitch(session, g, stitch_id)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.STITCH_REMOVED,
            {"stitch": str(stitch_id), "before": _dump(before), "after": None},
        )


# ── worlds ──────────────────────────────────────────────────────────────────


def _default_world(models: list[str]) -> dict[str, Any]:
    """The default World's summary: every model seen, nothing hidden, filtered or stored."""
    return {
        "id": None,
        "name": DEFAULT_WORLD,
        "description": "",
        "models": sorted(models),
        "hidden": [],
        "fields": [],
        "window_from": None,
        "window_to": None,
        "bbox": None,
        "regions": [],
        "include_missing": False,
        "conditions": {},
        "neighbourhood": None,
        "updated_at": None,
    }


async def _world_out(session: AsyncSession, graph: Graph, world_name: str, principal: Principal) -> WorldOut:
    ws = await world_scope(session, graph, world_name, principal)
    models = []
    for model, content in ws.lens.models:
        full = await _model_out(session, model)
        if full.active_version is None:  # a Lens draws active versions only
            continue
        nodes, edges = _content_out(content, await model_icons(session, model.id))
        active = full.active_version.model_copy(update={"node_types": nodes, "edge_types": edges})
        models.append(
            full.model_copy(
                update={
                    "node_types": len(nodes),
                    "edge_types": len(edges),
                    "active_version": active,
                    "draft_version": None,
                }
            )
        )
    summary = (
        (await world_summary(session, graph, ws.world)).model_dump()
        if ws.world is not None
        else _default_world([m.name for m in await list_models(session, graph)])
    )
    return WorldOut(
        **summary,
        lens=GlobalModelOut(models=models, stitches=ws.lens.stitches),
        counts=ws.lens.counts,
        filters=ws.type_fields(),
        broken=ws.broken,
    )


async def _record_change(
    session: AsyncSession,
    recorder: AccessRecorder,
    context: AccessContext,
    principal: Principal,
    graph: Graph,
    action: AccessAction,
    detail: dict[str, Any],
    model: Model | None = None,
) -> None:
    """Write a governance event in the change's own session, so the two commit together or not at all.

    ``model`` adds the event to that model's day as well as the Graph's.
    """
    await recorder.record_in(
        session,
        action,
        context,
        graph_id=graph.id,
        user_id=principal.user_id,
        model_id=model.id if model else None,
        username=principal.username,
        via=principal.via,
        detail={"graph": graph.name, **detail},
    )


def _dump(model: BaseModel | None) -> dict[str, Any] | None:
    return model.model_dump(mode="json", exclude={"updated_at", "lens", "counts"}) if model else None


@router.get("/worlds")
async def worlds(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> WorldsOut:
    """The Graph's Worlds, by name; the default World is not listed."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return WorldsOut(worlds=[await world_summary(session, g, w) for w in await list_worlds(session, g)])


@router.get("/worlds/field-candidates")
async def world_field_candidates(
    graph: str, principal: CurrentPrincipal, database: DatabaseDep, models: str = ""
) -> list[Candidates]:
    """Per type of the named models (comma-separated): the properties each time and geo field may read."""
    names = {m for m in models.split(",") if m}
    async with database.session() as session:
        found = await actives(session, await get_graph(session, graph, principal.user_id))
        return field_candidates([(m, c) for m, c in found if m.name in names])


@router.post("/worlds", status_code=status.HTTP_201_CREATED)
async def create_a_world(
    graph: str,
    body: WorldIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> WorldOut:
    """Create a World: the models it sees, the types it hides, and the fields its filters read."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        world = await create_world(session, g, body)
        out = await _world_out(session, g, world.name, principal)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.WORLD_CHANGED,
            {"name": out.name, "before": None, "after": _dump(out)},
        )
    return out


@router.get("/worlds/{world}")
async def world(graph: str, world: str, principal: CurrentPrincipal, database: DatabaseDep) -> WorldOut:
    """A World with its Lens and the fields each type is filtered on; ``default`` answers the default World."""
    async with database.session() as session:
        return await _world_out(session, await get_graph(session, graph, principal.user_id), world, principal)


@router.patch("/worlds/{world}")
async def change_world(
    graph: str,
    world: str,
    body: WorldPatch,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> WorldOut:
    """Rename a World, or change what it sees, hides or filters."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        before = await world_summary(session, g, await get_world(session, g, world))
        changed = await update_world(session, g, world, body)
        out = await _world_out(session, g, changed.name, principal)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.WORLD_CHANGED,
            {"name": out.name, "before": _dump(before), "after": _dump(out)},
        )
    return out


@router.get("/worlds/{world}/delete-impact")
async def world_delete_impact(
    graph: str, world: str, principal: CurrentPrincipal, database: DatabaseDep
) -> DeleteImpact:
    """The boards that stop the World's delete; nothing changes."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await world_impact(session, await get_world(session, g, world))


@router.delete("/worlds/{world}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_world(
    graph: str,
    world: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Delete a World; refused while a board reads it."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        found = await get_world(session, g, world)
        refuse_blocked(await world_impact(session, found), f"The World {world}")
        before = await world_summary(session, g, found)
        await delete_world(session, g, world)
        await _record_change(
            session,
            recorder,
            context,
            principal,
            g,
            AccessAction.WORLD_CHANGED,
            {"name": world, "before": _dump(before), "after": None},
        )


# ── tags ────────────────────────────────────────────────────────────────────


@router.get("/tags")
async def tags(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> list[TagUse]:
    """Each tag in the active versions, with the number of properties it reaches."""
    async with database.session() as session:
        return await tags_in_use(session, await get_graph(session, graph, principal.user_id))


# ── reads inside a World ────────────────────────────────────────────────────


@router.get("/nodes")
async def world_nodes(
    graph: str,
    type: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    world: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
) -> ScopedRead:
    """Up to ``limit`` nodes of a type (``Model.type``), inside the World."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        connector = await require_graph_connector(request, session, g, principal)
        return await scoped_nodes(session, g, connector, principal, type_name=type, world=world, limit=limit)


@router.get("/nodes/{node_id}/expand")
async def world_expand(
    graph: str,
    node_id: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    world: str | None = None,
) -> list[ExpandRow]:
    """What a node expands to inside the World, one row per edge type or stitch and direction, with its count."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        connector = await require_graph_connector(request, session, g, principal)
        return await expand_counts(session, g, connector, principal, node_id=node_id, world=world)


@router.get("/nodes/{node_id}/neighbours")
async def world_neighbours(
    graph: str,
    node_id: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    world: str | None = None,
    via: str | None = None,
    direction: Literal["out", "in", "both"] = "both",
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
) -> ScopedRead:
    """A node and its neighbours along ``via`` in ``direction``, a page at a time, inside the World; 404 outside it."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        connector = await require_graph_connector(request, session, g, principal)
        return await scoped_neighbours(
            session,
            g,
            connector,
            principal,
            node_id=node_id,
            world=world,
            via=via,
            direction=direction,
            after=after,
            limit=limit,
        )


# ── queries ─────────────────────────────────────────────────────────────────


@router.post("/query")
async def query(
    graph: str, body: QueryPlan, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> PlanResult:
    """Run a QueryPlan in its World; the run is recorded, values left out."""
    caller = caller_of(principal)
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        connector = await require_graph_connector(request, session, g, principal)
        return await run_plan(session, g, connector, body, principal, caller=caller)


@router.post("/query/validate")
async def query_validate(
    graph: str, body: QueryPlan, principal: CurrentPrincipal, database: DatabaseDep
) -> list[PlanIssue]:
    """Every reason a QueryPlan cannot run; empty when it can. Nothing reaches the database."""
    async with database.session() as session:
        _, issues = await validate(session, await get_graph(session, graph, principal.user_id), body, principal)
        return issues


@router.post("/query/parse")
async def query_parse(
    graph: str, body: ParseRequest, principal: CurrentPrincipal, database: DatabaseDep
) -> ParseResult:
    """Typed Cypher or Gremlin read into a QueryPlan in its World, every issue on its line; no database is read."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await parse_text(session, g, principal, language=body.language, text=body.text, world=body.world)


@router.post("/query/explain")
async def query_explain(
    graph: str, body: QueryPlan, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> Explained:
    """A QueryPlan's compiled query and the database's plan for it, normalised."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await explain_plan(
            session, g, await require_graph_connector(request, session, g, principal), body, principal
        )


@router.get("/runs/{run_id}")
async def run_detail(graph: str, run_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> RunDetail:
    """One run with the model versions it read and its World's scope, for a panel's Read from."""
    async with database.session() as session:
        return await read_run(session, await get_graph(session, graph, principal.user_id), run_id)


@router.get("/query-runs")
async def query_runs(
    graph: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    since: datetime | None = None,
    shape: str | None = None,
) -> QueryLog:
    """The latest runs and the timings per shape; ``shape`` narrows to one hash."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await query_log(session, g, since=since, shape=shape)


@router.get("/usage")
async def usage_by_model(
    graph: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    days: Annotated[int, Query(ge=1, le=MAX_DAYS)] = 30,
) -> GraphUsage:
    """Each model's queries in the last ``days``: the counts the Health tree shows."""
    async with database.session() as session:
        return await graph_usage(session, await get_graph(session, graph, principal.user_id), days=days)


@router.get("/models/{model}/usage")
async def usage(
    graph: str,
    model: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    days: Annotated[int, Query(ge=1, le=MAX_DAYS)] = 30,
) -> ModelUsage:
    """How the model's types, properties and stitches were read in the last ``days``, with signals."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await model_usage(session, g, await get_model(session, g, model), days=days)


@router.get("/models/{model}/performance")
async def performance(
    graph: str,
    model: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    days: Annotated[int, Query(ge=1, le=MAX_DAYS)] = 30,
) -> ModelPerformance:
    """How fast the model's runs were in the last ``days``: percentiles, errors, each shape and its advice."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await model_performance(session, g, await get_model(session, g, model), days=days)
