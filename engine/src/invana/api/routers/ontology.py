"""``/api/graphs/{graph}/…``: a Graph's models, their versions, the draft, publishing, the global model,
Worlds, guardrails and QueryPlans.

Anyone signed in reads; modellers and admins build models (drafts, stitches) and
publish and repair them; admins delete models and change Worlds and guardrails.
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

from invana.api.auth.deps import AdminPrincipal, CurrentPrincipal, ModellerPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep, call_record
from invana.backend.access.identity.models import Principal, User
from invana.backend.access.record.recorder import AccessAction, AccessContext, AccessRecorder
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import GraphConnector, IndexInfo, IndexKind
from invana.backend.core.db import utcnow
from invana.backend.core.errors import InvanaError, NotFound, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.graphs.graphs import Graph, get_graph, graph_connection
from invana.backend.ontology.exchange import FORMATS, Format, read, write
from invana.backend.ontology.exchange.rdf import Syntax
from invana.backend.ontology.exchange.report import ImportReport
from invana.backend.ontology.introspect import Finding, Reason, adopt, draft_from_data, drift
from invana.backend.ontology.models.base import Content, Model, ModelVersion, Property
from invana.backend.ontology.models.diff import Change, diff
from invana.backend.ontology.models.hierarchy import effective
from invana.backend.ontology.models.publish import DraftCheck, check_draft, publish, repair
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
    start_draft,
    update_edge_type,
    update_model,
    update_node_type,
    version_content,
)
from invana.backend.ontology.queryplan.ir import PlanIssue, QueryPlan
from invana.backend.ontology.queryplan.log import Caller, CallerKind, QueryLog, query_log
from invana.backend.ontology.queryplan.run import Explained, PlanResult, explain_plan, run_plan
from invana.backend.ontology.queryplan.text.parse import ParseRequest, ParseResult, parse_text
from invana.backend.ontology.queryplan.validator import validate
from invana.backend.ontology.scope.access import (
    WorldAccessIn,
    WorldAccessOut,
    set_world_access,
    usable_world_ids,
    world_access,
)
from invana.backend.ontology.scope.fields import Candidates, field_candidates
from invana.backend.ontology.scope.guardrails import (
    GuardrailIn,
    GuardrailOut,
    GuardrailPatch,
    TargetMatches,
    create_guardrail,
    delete_guardrail,
    list_guardrails,
    target_matches,
    update_guardrail,
)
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
    StitchState,
    Suggestion,
    check_edge_type,
    check_stitch,
    declare_stitch,
    delete_stitch,
    list_stitches,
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
    properties: list[Property]
    inherited: list[InheritedOut]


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
    properties: list[Property]


class VersionOut(BaseModel):
    """A version without its types."""

    number: int
    state: str
    note: str
    published_at: datetime | None
    published_by: str | None  # a username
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
    staged: int  # changes in the draft against the active version
    drift: int | None  # findings at the last drift check
    updated_at: datetime


class ModelOut(ModelSummaryOut):
    """A model with its active version and its draft."""

    active_version: VersionContentOut | None
    draft_version: VersionContentOut | None


class ModelIn(BaseModel):
    """A new, empty model."""

    name: str
    description: str = ""


class ModelPatch(BaseModel):
    """What to change on a model; a field left out stays."""

    name: str | None = None
    description: str | None = None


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

    note: str = ""
    drop_undeclared: bool = False  # also drop indexes the active version asked for and the draft does not


class FromDataIn(BaseModel):
    """The new model's name and the labels to draft it from."""

    name: str
    labels: list[str]


class FromDataOut(BaseModel):
    """The model drafted from the data, and why each choice was made."""

    model: ModelOut
    reasons: list[Reason]


class DriftOut(BaseModel):
    """Every mismatch between the Graph's active versions and its database, as of ``checked_at``."""

    checked_at: datetime
    findings: list[Finding]


class RepairOut(BaseModel):
    """The indexes and constraints a repair created."""

    created: list[IndexInfo]


class AdoptIn(BaseModel):
    """An index the database holds, to declare in the draft."""

    label: str
    keys: tuple[str, ...]
    kind: IndexKind


class GlobalModelOut(BaseModel):
    """Every model's active version and the active stitches, for the global model board."""

    models: list[ModelOut]
    stitches: list[StitchOut]


class WorldOut(WorldSummary):
    """A World with its Lens: the global model as the World sees it, the counts, and what each type is filtered on."""

    lens: GlobalModelOut
    counts: LensCounts
    filters: list[TypeFields]  # every type it sees, with the property each filter reads
    broken: list[str]  # Model.type.property fields whose property is gone; the World refuses reads until re-picked
    access: WorldAccessOut | None  # who may use it; admins only


class WorldListed(WorldSummary):
    """A World as listed, with who may use it (admins only)."""

    access: WorldAccessOut | None


class WorldsOut(BaseModel):
    """The Worlds the caller may use, and whether they may use the default World."""

    worlds: list[WorldListed]
    can_use_default: bool
    default_access: WorldAccessOut | None  # admins only


# ── helpers ─────────────────────────────────────────────────────────────────


def _content_out(content: Content) -> tuple[list[NodeTypeOut], list[EdgeTypeOut]]:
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
            properties=t.properties,
            inherited=[InheritedOut(source=i.source, property=i.property) for i in types[t.key].inherited],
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
            properties=e.properties,
        )
        for e in content.edge_types
    ]
    return nodes, edges


async def _username(session: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    user = await session.get(User, user_id) if user_id else None
    return user.username if user else None


async def _version_out(session: AsyncSession, version: ModelVersion) -> VersionOut:
    return VersionOut(
        number=version.number,
        state=version.state.value,
        note=version.note,
        published_at=version.published_at,
        published_by=await _username(session, version.published_by),
        created_at=version.created_at,
    )


async def _version_content_out(session: AsyncSession, version: ModelVersion) -> VersionContentOut:
    nodes, edges = _content_out(await version_content(session, version))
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
        staged=len(diff(active_content, draft_content)) if draft_content else 0,
        drift=model.drift,
        updated_at=model.updated_at,
        active_version=await _version_content_out(session, active) if active else None,
        draft_version=await _version_content_out(session, draft) if draft else None,
    )


async def _summary(session: AsyncSession, model: Model) -> ModelSummaryOut:
    full = await _model_out(session, model)
    return ModelSummaryOut(**full.model_dump(exclude={"active_version", "draft_version"}))


async def _connector(request: Request, session: AsyncSession, graph: Graph, principal: Principal) -> Guarded | None:
    """The Graph's connector, guarded for ``principal``; ``None`` when its kind is not installed."""
    connection = await graph_connection(session, graph)
    try:
        connector_registry.get(connection.kind)
    except NotFound:
        return None
    pool: ConnectorPool = request.app.state.connector_pool
    guarded = await pool.guarded(connection, principal, call_record(request))
    return guarded if isinstance(guarded.connector, GraphConnector) else None


# ── models ──────────────────────────────────────────────────────────────────


@router.get("/models")
async def models(graph: str, _: CurrentPrincipal, database: DatabaseDep) -> list[ModelSummaryOut]:
    """Every model in the Graph, by name."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return [await _summary(session, m) for m in await list_models(session, g)]


@router.post("/models", status_code=status.HTTP_201_CREATED)
async def create(graph: str, body: ModelIn, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Create an empty model; its v1 is a draft."""
    async with database.session() as session:
        model = await create_model(
            session, await get_graph(session, graph), name=body.name, description=body.description
        )
        await session.refresh(model)
        return await _model_out(session, model)


@router.post("/models/import", status_code=status.HTTP_201_CREATED)
async def import_model(
    graph: str, body: ImportIn, response: Response, _: ModellerPrincipal, database: DatabaseDep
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
        model = await create_model_from_draft(session, await get_graph(session, graph), draft)
        await session.refresh(model)
        return ImportOut(model=await _model_out(session, model), draft=draft, report=report)


@router.get("/starters")
async def list_starters(graph: str, _: CurrentPrincipal) -> list[Starter]:
    """The models that ship with Invana."""
    return starters()


@router.post("/models/from-starter/{name}", status_code=status.HTTP_201_CREATED)
async def from_starter(graph: str, name: str, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Copy a starter into the Graph as a new model whose v1 is a draft."""
    draft = load_starter(name)
    async with database.session() as session:
        model = await create_model_from_draft(session, await get_graph(session, graph), draft)
        await session.refresh(model)
        return await _model_out(session, model)


@router.post("/models/draft-from-data", status_code=status.HTTP_201_CREATED)
async def from_data(
    graph: str, body: FromDataIn, request: Request, principal: ModellerPrincipal, database: DatabaseDep
) -> FromDataOut:
    """Draft a new model from the picked labels and the relationship types joining them; each choice says why."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        model, reasons = await draft_from_data(
            session, g, await _require_connector(request, session, g, principal), name=body.name, labels=body.labels
        )
        await session.refresh(model)
        return FromDataOut(model=await _model_out(session, model), reasons=reasons)


@router.get("/models/{model}")
async def model(graph: str, model: str, _: CurrentPrincipal, database: DatabaseDep) -> ModelOut:
    """A model with its active version and its draft."""
    async with database.session() as session:
        return await _model_out(session, await get_model(session, await get_graph(session, graph), model))


@router.patch("/models/{model}")
async def update(graph: str, model: str, body: ModelPatch, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Rename a model or change its description."""
    async with database.session() as session:
        changed = await update_model(
            session, await get_graph(session, graph), model, new_name=body.name, description=body.description
        )
        await session.refresh(changed)
        return await _model_out(session, changed)


@router.delete("/models/{model}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(graph: str, model: str, _: AdminPrincipal, database: DatabaseDep) -> None:
    """Delete a model with every version."""
    async with database.session() as session:
        await delete_model(session, await get_graph(session, graph), model)


@router.get("/models/{model}/export")
async def export(
    graph: str,
    model: str,
    fmt: Annotated[Format, Query(alias="format")],
    _: CurrentPrincipal,
    database: DatabaseDep,
    version: int | None = None,
    syntax: Syntax = Syntax.TURTLE,
) -> Response:
    """A version as a file in ``format``: the one asked for, else the active one, else the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        chosen = (
            await get_version(session, m, version)
            if version is not None
            else (await active_version(session, m) or await draft_version(session, m))
        )
        if chosen is None:
            raise NotFound(f"{m.name} has no version.")
        text = write(fmt, m.name, m.description, await version_content(session, chosen), syntax)
    exchange = FORMATS[fmt]
    filename = exchange.filename(m.name, chosen.number, syntax)
    return Response(
        text,
        media_type=exchange.media_type(syntax),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── versions ────────────────────────────────────────────────────────────────


@router.get("/models/{model}/versions")
async def versions(graph: str, model: str, _: CurrentPrincipal, database: DatabaseDep) -> list[VersionOut]:
    """Every version, newest first."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        return [await _version_out(session, v) for v in await list_versions(session, m)]


@router.get("/models/{model}/versions/{number}")
async def version(graph: str, model: str, number: int, _: CurrentPrincipal, database: DatabaseDep) -> VersionContentOut:
    """One version with its types."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        return await _version_content_out(session, await get_version(session, m, number))


@router.get("/models/{model}/versions/{number}/diff")
async def version_diff(
    graph: str, model: str, number: int, _: CurrentPrincipal, database: DatabaseDep, against: int | None = None
) -> list[Change]:
    """What changed from ``against`` (default: the version before) to ``number``."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        newer = await version_content(session, await get_version(session, m, number))
        base = against if against is not None else number - 1
        older = await version_content(session, await get_version(session, m, base)) if base >= 1 else None
        return diff(older, newer)


# ── the draft ───────────────────────────────────────────────────────────────


@router.post("/models/{model}/draft", status_code=status.HTTP_201_CREATED)
async def draft(graph: str, model: str, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Start a draft as a copy of the active version."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await start_draft(session, m)
        return await _model_out(session, m)


@router.delete("/models/{model}/draft", status_code=status.HTTP_204_NO_CONTENT)
async def discard(graph: str, model: str, _: ModellerPrincipal, database: DatabaseDep) -> None:
    """Discard the draft and everything staged in it."""
    async with database.session() as session:
        await discard_draft(session, await get_model(session, await get_graph(session, graph), model))


@router.post("/models/{model}/draft/node-types", status_code=status.HTTP_201_CREATED)
async def add_node(graph: str, model: str, body: NodeTypeIn, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Add a node type to the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await add_node_type(session, m, body)
        return await _model_out(session, m)


@router.patch("/models/{model}/draft/node-types/{key}")
async def change_node(
    graph: str, model: str, key: uuid.UUID, body: NodeTypePatch, _: ModellerPrincipal, database: DatabaseDep
) -> ModelOut:
    """Change a node type in the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await update_node_type(session, m, key, body)
        return await _model_out(session, m)


@router.delete("/models/{model}/draft/node-types/{key}")
async def remove_node(graph: str, model: str, key: uuid.UUID, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Remove a node type from the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await remove_node_type(session, m, key)
        return await _model_out(session, m)


@router.post("/models/{model}/draft/edge-types", status_code=status.HTTP_201_CREATED)
async def add_edge(graph: str, model: str, body: EdgeTypeIn, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Add an edge type to the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await add_edge_type(session, m, body)
        return await _model_out(session, m)


@router.patch("/models/{model}/draft/edge-types/{key}")
async def change_edge(
    graph: str, model: str, key: uuid.UUID, body: EdgeTypePatch, _: ModellerPrincipal, database: DatabaseDep
) -> ModelOut:
    """Change an edge type in the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await update_edge_type(session, m, key, body)
        return await _model_out(session, m)


@router.delete("/models/{model}/draft/edge-types/{key}")
async def remove_edge(graph: str, model: str, key: uuid.UUID, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Remove an edge type from the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await remove_edge_type(session, m, key)
        return await _model_out(session, m)


@router.post("/models/{model}/draft/edge-types/check")
async def edge_type_check(
    graph: str, model: str, body: EdgeTypeCheckIn, request: Request, principal: ModellerPrincipal, database: DatabaseDep
) -> EdgeTypeCheck:
    """Whether the data has an edge type between two of the model's node types, before it is added."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        m = await get_model(session, g, model)
        return await check_edge_type(session, m, await _require_connector(request, session, g, principal), body)


@router.get("/models/{model}/draft/check")
async def check(
    graph: str, model: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> DraftCheck:
    """The draft's staged changes, its issues and the database changes publishing would make."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await check_draft(
            session, await get_model(session, g, model), await _connector(request, session, g, principal)
        )


@router.post("/models/{model}/publish")
async def publish_draft(
    graph: str, model: str, body: PublishIn, request: Request, principal: ModellerPrincipal, database: DatabaseDep
) -> ModelOut:
    """Publish the draft: create its indexes and constraints, then make it active."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        m = await get_model(session, g, model)
        connector = await _connector(request, session, g, principal)
        await publish(
            session,
            m,
            connector,
            note=body.note,
            drop_undeclared=body.drop_undeclared,
            publisher_id=principal.user_id,
        )
        await _refresh_drift(session, g, connector)
        return await _model_out(session, m)


# ── drift ───────────────────────────────────────────────────────────────────


async def _refresh_drift(session: AsyncSession, graph: Graph, connector: Guarded | None) -> None:
    """Recount drift after a change to the database; a source that does not answer leaves the last counts."""
    if connector is None:
        return
    try:
        await drift(session, graph, connector)
    except InvanaError as error:
        log.warning("drift_refresh_failed", graph=graph.name, error=error.detail)


async def _require_connector(request: Request, session: AsyncSession, graph: Graph, principal: Principal) -> Guarded:
    connector = await _connector(request, session, graph, principal)
    if connector is None:
        raise ValidationFailed(f"The connector of {graph.name} is not installed.")
    return connector


@router.get("/database")
async def database_drift(graph: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> DriftOut:
    """Run drift: every mismatch between the active versions and the database. The counts are stored."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        findings = await drift(session, g, await _require_connector(request, session, g, principal))
        return DriftOut(checked_at=g.drift_checked_at or utcnow(), findings=findings)


@router.post("/models/{model}/repair")
async def repair_model(
    graph: str,
    model: str,
    request: Request,
    principal: ModellerPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> RepairOut:
    """Create the indexes and constraints the active version declares and the database lacks; no new version."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        m = await get_model(session, g, model)
        connector = await _require_connector(request, session, g, principal)
        created = await repair(session, m, connector)
        await _refresh_drift(session, g, connector)
    await recorder.record(
        AccessAction.MODEL_REPAIRED,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={"graph": graph, "model": model, "created": [i.default_name() for i in created]},
    )
    return RepairOut(created=created)


@router.post("/models/{model}/draft/adopt")
async def adopt_index(graph: str, model: str, body: AdoptIn, _: ModellerPrincipal, database: DatabaseDep) -> ModelOut:
    """Declare an index the database holds in the draft, started if there is none; the database does not change."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await adopt(session, m, IndexInfo(label=body.label, keys=body.keys, kind=body.kind))
        return await _model_out(session, m)


# ── the global model ────────────────────────────────────────────────────────


@router.get("/global-model")
async def global_model(graph: str, _: CurrentPrincipal, database: DatabaseDep) -> GlobalModelOut:
    """Every model with its active version and draft, for the board."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return GlobalModelOut(
            models=[await _model_out(session, m) for m in await list_models(session, g)],
            stitches=[s for s in await list_stitches(session, g) if s.state is StitchState.ACTIVE],
        )


# ── stitches ────────────────────────────────────────────────────────────────


@router.get("/stitches")
async def stitches(graph: str, _: CurrentPrincipal, database: DatabaseDep) -> list[StitchOut]:
    """Every stitch in the Graph, active and removed."""
    async with database.session() as session:
        return await list_stitches(session, await get_graph(session, graph))


@router.post("/stitches/check")
async def stitch_check(
    graph: str, body: StitchIn, request: Request, principal: ModellerPrincipal, database: DatabaseDep
) -> StitchCheck:
    """What a stitch would join: matching values for an anchor, whether the data holds a relationship."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await check_stitch(session, g, await _require_connector(request, session, g, principal), body)


@router.get("/stitches/suggestions")
async def stitch_suggestions(
    graph: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> list[Suggestion]:
    """Anchors the data suggests: key properties in two models whose sampled values overlap."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await suggest_anchors(session, g, await _require_connector(request, session, g, principal))


@router.post("/stitches", status_code=status.HTTP_201_CREATED)
async def declare(
    graph: str, body: StitchIn, request: Request, principal: ModellerPrincipal, database: DatabaseDep
) -> StitchOut:
    """Declare a stitch; it is active at once."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        connector = await _require_connector(request, session, g, principal)
        return await declare_stitch(session, g, connector, body, created_by=principal.user_id)


@router.patch("/stitches/{stitch_id}")
async def change_stitch(
    graph: str, stitch_id: uuid.UUID, body: StitchPatch, _: ModellerPrincipal, database: DatabaseDep
) -> StitchOut:
    """Rename a relationship stitch, or change whether queries may cross it."""
    async with database.session() as session:
        return await update_stitch(session, await get_graph(session, graph), stitch_id, body)


@router.delete("/stitches/{stitch_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_stitch(graph: str, stitch_id: uuid.UUID, _: ModellerPrincipal, database: DatabaseDep) -> None:
    """Delete a stitch."""
    async with database.session() as session:
        await delete_stitch(session, await get_graph(session, graph), stitch_id)


# ── worlds ──────────────────────────────────────────────────────────────────


async def _world_out(session: AsyncSession, graph: Graph, world_name: str, principal: Principal) -> WorldOut:
    ws = await world_scope(session, graph, world_name, principal)
    if ws.world is None:
        raise NotFound("The default World is not stored: it sees every model; its access is in the Worlds list.")
    models = []
    for model, content in ws.lens.models:
        full = await _model_out(session, model)
        if full.active_version is None:  # a Lens draws active versions only
            continue
        nodes, edges = _content_out(content)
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
    summary = await world_summary(session, graph, ws.world)
    return WorldOut(
        **summary.model_dump(),
        lens=GlobalModelOut(models=models, stitches=ws.lens.stitches),
        counts=ws.lens.counts,
        filters=ws.type_fields(),
        broken=ws.broken,
        access=await world_access(session, graph, ws.world) if principal.is_admin else None,
    )


async def _record_change(
    recorder: AccessRecorder,
    context: AccessContext,
    principal: Principal,
    action: AccessAction,
    detail: dict[str, Any],
) -> None:
    await recorder.record(
        action,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail=detail,
    )


def _dump(model: BaseModel | None) -> dict[str, Any] | None:
    return model.model_dump(mode="json", exclude={"updated_at", "lens", "counts", "access"}) if model else None


@router.get("/worlds")
async def worlds(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> WorldsOut:
    """The Worlds the caller may use, by name, and whether they may use the default World, which is not listed."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        usable = await usable_world_ids(session, g, principal)
        admin = principal.is_admin
        listed = [
            WorldListed(
                **(await world_summary(session, g, w)).model_dump(),
                access=await world_access(session, g, w) if admin else None,
            )
            for w in await list_worlds(session, g)
            if usable is None or w.id in usable
        ]
        return WorldsOut(
            worlds=listed,
            can_use_default=usable is None or None in usable,
            default_access=await world_access(session, g, None) if admin else None,
        )


@router.get("/worlds/field-candidates")
async def world_field_candidates(
    graph: str, _: CurrentPrincipal, database: DatabaseDep, models: str = ""
) -> list[Candidates]:
    """Per type of the named models (comma-separated): the properties each time and geo field may read."""
    names = {m for m in models.split(",") if m}
    async with database.session() as session:
        found = await actives(session, await get_graph(session, graph))
        return field_candidates([(m, c) for m, c in found if m.name in names])


@router.post("/worlds", status_code=status.HTTP_201_CREATED)
async def create_a_world(
    graph: str,
    body: WorldIn,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> WorldOut:
    """Create a World: the models it sees, the types it hides, and the fields its filters read."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        world = await create_world(session, g, body)
        out = await _world_out(session, g, world.name, principal)
    await _record_change(
        recorder,
        context,
        principal,
        AccessAction.WORLD_CHANGED,
        {"graph": graph, "name": out.name, "before": None, "after": _dump(out)},
    )
    return out


@router.get("/worlds/{world}")
async def world(graph: str, world: str, principal: CurrentPrincipal, database: DatabaseDep) -> WorldOut:
    """A World with its Lens and the fields each type is filtered on; ``world.denied`` unless the caller may use it."""
    async with database.session() as session:
        return await _world_out(session, await get_graph(session, graph), world, principal)


@router.patch("/worlds/{world}")
async def change_world(
    graph: str,
    world: str,
    body: WorldPatch,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> WorldOut:
    """Rename a World, or change what it sees, hides or filters."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        before = await world_summary(session, g, await get_world(session, g, world))
        changed = await update_world(session, g, world, body)
        out = await _world_out(session, g, changed.name, principal)
    await _record_change(
        recorder,
        context,
        principal,
        AccessAction.WORLD_CHANGED,
        {"graph": graph, "name": out.name, "before": _dump(before), "after": _dump(out)},
    )
    return out


@router.delete("/worlds/{world}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_world(
    graph: str,
    world: str,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Delete a World."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        before = await world_summary(session, g, await get_world(session, g, world))
        await delete_world(session, g, world)
    await _record_change(
        recorder,
        context,
        principal,
        AccessAction.WORLD_CHANGED,
        {"graph": graph, "name": world, "before": _dump(before), "after": None},
    )


@router.put("/worlds/{world}/access")
async def change_world_access(
    graph: str,
    world: str,
    body: WorldAccessIn,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> WorldAccessOut:
    """Replace who may use a World, ``default`` for the default World; admins always may."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        w = None if world == DEFAULT_WORLD else await get_world(session, g, world)
        before = await world_access(session, g, w)
        after = await set_world_access(session, g, w, body)
    await _record_change(
        recorder,
        context,
        principal,
        AccessAction.WORLD_CHANGED,
        {
            "graph": graph,
            "name": world,
            "before": {"access": before.model_dump(mode="json")},
            "after": {"access": after.model_dump(mode="json")},
        },
    )
    return after


# ── guardrails ──────────────────────────────────────────────────────────────


async def _guardrail(session: AsyncSession, graph: Graph, rail_id: uuid.UUID) -> GuardrailOut | None:
    return next((r for r in await list_guardrails(session, graph) if r.id == rail_id), None)


@router.get("/guardrails")
async def guardrails(graph: str, _: CurrentPrincipal, database: DatabaseDep) -> list[GuardrailOut]:
    """Every guardrail of the Graph, with how many properties each matches."""
    async with database.session() as session:
        return await list_guardrails(session, await get_graph(session, graph))


@router.get("/guardrails/matches")
async def guardrail_matches(graph: str, target: str, _: AdminPrincipal, database: DatabaseDep) -> TargetMatches:
    """What a target would match in the active versions, and why it cannot be saved, before it is."""
    async with database.session() as session:
        return await target_matches(session, await get_graph(session, graph), target.strip())


@router.post("/guardrails", status_code=status.HTTP_201_CREATED)
async def create_a_guardrail(
    graph: str,
    body: GuardrailIn,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> GuardrailOut:
    """Add a guardrail; it is in force at once, in every World."""
    async with database.session() as session:
        out = await create_guardrail(session, await get_graph(session, graph), body)
    await _record_change(
        recorder,
        context,
        principal,
        AccessAction.GUARDRAIL_CHANGED,
        {"graph": graph, "name": out.name, "before": None, "after": _dump(out)},
    )
    return out


@router.patch("/guardrails/{rail_id}")
async def change_guardrail(
    graph: str,
    rail_id: uuid.UUID,
    body: GuardrailPatch,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> GuardrailOut:
    """Rename a guardrail, or change its rule or target."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        before = await _guardrail(session, g, rail_id)
        out = await update_guardrail(session, g, rail_id, body)
    await _record_change(
        recorder,
        context,
        principal,
        AccessAction.GUARDRAIL_CHANGED,
        {"graph": graph, "name": out.name, "before": _dump(before), "after": _dump(out)},
    )
    return out


@router.delete("/guardrails/{rail_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_guardrail(
    graph: str,
    rail_id: uuid.UUID,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Delete a guardrail."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        before = await _guardrail(session, g, rail_id)
        await delete_guardrail(session, g, rail_id)
    await _record_change(
        recorder,
        context,
        principal,
        AccessAction.GUARDRAIL_CHANGED,
        {"graph": graph, "name": before.name if before else None, "before": _dump(before), "after": None},
    )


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
        g = await get_graph(session, graph)
        connector = await _require_connector(request, session, g, principal)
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
        g = await get_graph(session, graph)
        connector = await _require_connector(request, session, g, principal)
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
        g = await get_graph(session, graph)
        connector = await _require_connector(request, session, g, principal)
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
    """Run a QueryPlan in its World, guardrails applied; the run is recorded, values left out."""
    caller = Caller(kind=CallerKind.API_KEY if principal.via == "api_key" else CallerKind.USER, id=principal.user_id)
    async with database.session() as session:
        g = await get_graph(session, graph)
        connector = await _require_connector(request, session, g, principal)
        return await run_plan(session, g, connector, body, principal, caller=caller)


@router.post("/query/validate")
async def query_validate(
    graph: str, body: QueryPlan, principal: CurrentPrincipal, database: DatabaseDep
) -> list[PlanIssue]:
    """Every reason a QueryPlan cannot run; empty when it can. Nothing reaches the database."""
    async with database.session() as session:
        _, issues = await validate(session, await get_graph(session, graph), body, principal)
        return issues


@router.post("/query/parse")
async def query_parse(
    graph: str, body: ParseRequest, principal: CurrentPrincipal, database: DatabaseDep
) -> ParseResult:
    """Typed Cypher or Gremlin read into a QueryPlan in its World, every issue on its line; no database is read."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await parse_text(session, g, principal, language=body.language, text=body.text, world=body.world)


@router.post("/query/explain")
async def query_explain(
    graph: str, body: QueryPlan, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> Explained:
    """A QueryPlan's compiled query and the database's plan for it, normalised."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await explain_plan(session, g, await _require_connector(request, session, g, principal), body, principal)


@router.get("/query-runs")
async def query_runs(
    graph: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    since: datetime | None = None,
    shape: str | None = None,
    mine: bool = False,
) -> QueryLog:
    """The latest runs and the timings per shape, in the Worlds the caller may use; ``shape`` narrows to one hash.

    ``mine`` keeps the caller's own runs.
    """
    async with database.session() as session:
        g = await get_graph(session, graph)
        usable = await usable_world_ids(session, g, principal)
        caller = principal.user_id if mine else None
        return await query_log(session, g, since=since, shape=shape, worlds=usable, caller_id=caller)
