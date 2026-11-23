"""``/api/graphs/{graph}/…``: a Graph's models, their versions, the draft, publishing, the global model,
Worlds, guardrails and QueryPlans.

Anyone signed in reads; admins change. Only a draft changes, and publishing is
the one step that writes to the graph database (its indexes and constraints).
Every function here calls the ontology backend, which an assistant calls too.
"""

import uuid
from datetime import datetime

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.auth.deps import AdminPrincipal, CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep
from invana.backend.access.identity.models import User
from invana.backend.access.record.recorder import AccessAction
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import GraphConnector, IndexInfo, IndexKind
from invana.backend.core.db import utcnow
from invana.backend.core.errors import InvanaError, NotFound, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.graphs.graphs import Graph, get_graph, graph_connection
from invana.backend.ontology.introspect import Finding, Reason, adopt, draft_from_data, drift
from invana.backend.ontology.models.base import Content, Model, ModelVersion, Property
from invana.backend.ontology.models.diff import Change, diff
from invana.backend.ontology.models.linkml import from_linkml, to_linkml
from invana.backend.ontology.models.publish import DraftCheck, check_draft, publish, repair
from invana.backend.ontology.models.store import (
    EdgeTypeIn,
    EdgeTypePatch,
    NodeTypeIn,
    NodeTypePatch,
    active_version,
    add_edge_type,
    add_node_type,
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
from invana.backend.ontology.queryplan.validator import validate
from invana.backend.ontology.scope.guardrails import (
    GuardrailIn,
    GuardrailOut,
    GuardrailPatch,
    create_guardrail,
    delete_guardrail,
    list_guardrails,
    update_guardrail,
)
from invana.backend.ontology.scope.world import (
    LensCounts,
    WorldIn,
    WorldPatch,
    WorldSummary,
    create_world,
    delete_world,
    get_world,
    lens,
    list_worlds,
    update_world,
    world_summary,
)
from invana.backend.ontology.stitches import (
    StitchCheck,
    StitchIn,
    StitchOut,
    StitchPatch,
    StitchState,
    Suggestion,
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


class NodeTypeOut(BaseModel):
    """A node type, with the label it maps to."""

    key: uuid.UUID
    name: str
    label: str  # in the database
    description: str
    properties: list[Property]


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


class LinkMLIn(BaseModel):
    """A LinkML schema to import as a new model."""

    linkml: str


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
    """A World with its Lens: the global model as the World sees it, and the counts."""

    lens: GlobalModelOut
    counts: LensCounts


# ── helpers ─────────────────────────────────────────────────────────────────


def _content_out(content: Content) -> tuple[list[NodeTypeOut], list[EdgeTypeOut]]:
    names = {t.key: t.name for t in content.node_types}
    nodes = [
        NodeTypeOut(key=t.key, name=t.name, label=t.db_label, description=t.description, properties=t.properties)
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


async def _connector(request: Request, session: AsyncSession, graph: Graph) -> GraphConnector | None:
    """The Graph's connector, which counts the data for a publish; ``None`` when its kind is not installed."""
    connection = await graph_connection(session, graph)
    try:
        connector_registry.get(connection.kind)
    except NotFound:
        return None
    pool: ConnectorPool = request.app.state.connector_pool
    connector = await pool.get(connection)
    return connector if isinstance(connector, GraphConnector) else None


# ── models ──────────────────────────────────────────────────────────────────


@router.get("/models")
async def models(graph: str, _: CurrentPrincipal, database: DatabaseDep) -> list[ModelSummaryOut]:
    """Every model in the Graph, by name."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return [await _summary(session, m) for m in await list_models(session, g)]


@router.post("/models", status_code=status.HTTP_201_CREATED)
async def create(graph: str, body: ModelIn, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
    """Create an empty model; its v1 is a draft."""
    async with database.session() as session:
        model = await create_model(
            session, await get_graph(session, graph), name=body.name, description=body.description
        )
        await session.refresh(model)
        return await _model_out(session, model)


@router.post("/models/import", status_code=status.HTTP_201_CREATED)
async def import_linkml(graph: str, body: LinkMLIn, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
    """Create a model from a LinkML schema; its v1 is a draft holding the schema's types."""
    draft = from_linkml(body.linkml)
    async with database.session() as session:
        model = await create_model_from_draft(session, await get_graph(session, graph), draft)
        await session.refresh(model)
        return await _model_out(session, model)


@router.get("/starters")
async def list_starters(graph: str, _: CurrentPrincipal) -> list[Starter]:
    """The models that ship with Invana."""
    return starters()


@router.post("/models/from-starter/{name}", status_code=status.HTTP_201_CREATED)
async def from_starter(graph: str, name: str, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
    """Copy a starter into the Graph as a new model whose v1 is a draft."""
    draft = load_starter(name)
    async with database.session() as session:
        model = await create_model_from_draft(session, await get_graph(session, graph), draft)
        await session.refresh(model)
        return await _model_out(session, model)


@router.post("/models/draft-from-data", status_code=status.HTTP_201_CREATED)
async def from_data(
    graph: str, body: FromDataIn, request: Request, _: AdminPrincipal, database: DatabaseDep
) -> FromDataOut:
    """Draft a new model from the picked labels and the relationship types joining them; each choice says why."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        model, reasons = await draft_from_data(
            session, g, await _require_connector(request, session, g), name=body.name, labels=body.labels
        )
        await session.refresh(model)
        return FromDataOut(model=await _model_out(session, model), reasons=reasons)


@router.get("/models/{model}")
async def model(graph: str, model: str, _: CurrentPrincipal, database: DatabaseDep) -> ModelOut:
    """A model with its active version and its draft."""
    async with database.session() as session:
        return await _model_out(session, await get_model(session, await get_graph(session, graph), model))


@router.patch("/models/{model}")
async def update(graph: str, model: str, body: ModelPatch, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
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


@router.get("/models/{model}/linkml")
async def linkml(
    graph: str, model: str, _: CurrentPrincipal, database: DatabaseDep, version: int | None = None
) -> Response:
    """A version as LinkML YAML: the one asked for, else the active one, else the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        chosen = (
            await get_version(session, m, version)
            if version is not None
            else (await active_version(session, m) or await draft_version(session, m))
        )
        if chosen is None:
            raise NotFound(f"{m.name} has no version.")
        text = to_linkml(m.name, m.description, await version_content(session, chosen))
    return Response(
        text,
        media_type="application/yaml",
        headers={"Content-Disposition": f'attachment; filename="{m.name}-v{chosen.number}.yaml"'},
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
async def draft(graph: str, model: str, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
    """Start a draft as a copy of the active version."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await start_draft(session, m)
        return await _model_out(session, m)


@router.delete("/models/{model}/draft", status_code=status.HTTP_204_NO_CONTENT)
async def discard(graph: str, model: str, _: AdminPrincipal, database: DatabaseDep) -> None:
    """Discard the draft and everything staged in it."""
    async with database.session() as session:
        await discard_draft(session, await get_model(session, await get_graph(session, graph), model))


@router.post("/models/{model}/draft/node-types", status_code=status.HTTP_201_CREATED)
async def add_node(graph: str, model: str, body: NodeTypeIn, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
    """Add a node type to the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await add_node_type(session, m, body)
        return await _model_out(session, m)


@router.patch("/models/{model}/draft/node-types/{key}")
async def change_node(
    graph: str, model: str, key: uuid.UUID, body: NodeTypePatch, _: AdminPrincipal, database: DatabaseDep
) -> ModelOut:
    """Change a node type in the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await update_node_type(session, m, key, body)
        return await _model_out(session, m)


@router.delete("/models/{model}/draft/node-types/{key}")
async def remove_node(graph: str, model: str, key: uuid.UUID, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
    """Remove a node type from the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await remove_node_type(session, m, key)
        return await _model_out(session, m)


@router.post("/models/{model}/draft/edge-types", status_code=status.HTTP_201_CREATED)
async def add_edge(graph: str, model: str, body: EdgeTypeIn, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
    """Add an edge type to the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await add_edge_type(session, m, body)
        return await _model_out(session, m)


@router.patch("/models/{model}/draft/edge-types/{key}")
async def change_edge(
    graph: str, model: str, key: uuid.UUID, body: EdgeTypePatch, _: AdminPrincipal, database: DatabaseDep
) -> ModelOut:
    """Change an edge type in the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await update_edge_type(session, m, key, body)
        return await _model_out(session, m)


@router.delete("/models/{model}/draft/edge-types/{key}")
async def remove_edge(graph: str, model: str, key: uuid.UUID, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
    """Remove an edge type from the draft."""
    async with database.session() as session:
        m = await get_model(session, await get_graph(session, graph), model)
        await remove_edge_type(session, m, key)
        return await _model_out(session, m)


@router.get("/models/{model}/draft/check")
async def check(graph: str, model: str, request: Request, _: CurrentPrincipal, database: DatabaseDep) -> DraftCheck:
    """The draft's staged changes, its issues and the database changes publishing would make."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await check_draft(session, await get_model(session, g, model), await _connector(request, session, g))


@router.post("/models/{model}/publish")
async def publish_draft(
    graph: str, model: str, body: PublishIn, request: Request, principal: AdminPrincipal, database: DatabaseDep
) -> ModelOut:
    """Publish the draft: create its indexes and constraints, then make it active."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        m = await get_model(session, g, model)
        connector = await _connector(request, session, g)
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


async def _refresh_drift(session: AsyncSession, graph: Graph, connector: GraphConnector | None) -> None:
    """Recount drift after a change to the database; a source that does not answer leaves the last counts."""
    if connector is None:
        return
    try:
        await drift(session, graph, connector)
    except InvanaError as error:
        log.warning("drift_refresh_failed", graph=graph.name, error=error.detail)


async def _require_connector(request: Request, session: AsyncSession, graph: Graph) -> GraphConnector:
    connector = await _connector(request, session, graph)
    if connector is None:
        raise ValidationFailed(f"The connector of {graph.name} is not installed.")
    return connector


@router.get("/database")
async def database_drift(graph: str, request: Request, _: CurrentPrincipal, database: DatabaseDep) -> DriftOut:
    """Run drift: every mismatch between the active versions and the database. The counts are stored."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        findings = await drift(session, g, await _require_connector(request, session, g))
        return DriftOut(checked_at=g.drift_checked_at or utcnow(), findings=findings)


@router.post("/models/{model}/repair")
async def repair_model(
    graph: str,
    model: str,
    request: Request,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> RepairOut:
    """Create the indexes and constraints the active version declares and the database lacks; no new version."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        m = await get_model(session, g, model)
        connector = await _require_connector(request, session, g)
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
async def adopt_index(graph: str, model: str, body: AdoptIn, _: AdminPrincipal, database: DatabaseDep) -> ModelOut:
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
    graph: str, body: StitchIn, request: Request, _: AdminPrincipal, database: DatabaseDep
) -> StitchCheck:
    """What a stitch would join: matching values for an anchor, whether the data holds a relationship."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await check_stitch(session, g, await _require_connector(request, session, g), body)


@router.get("/stitches/suggestions")
async def stitch_suggestions(
    graph: str, request: Request, _: CurrentPrincipal, database: DatabaseDep
) -> list[Suggestion]:
    """Anchors the data suggests: key properties in two models whose sampled values overlap."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await suggest_anchors(session, g, await _require_connector(request, session, g))


@router.post("/stitches", status_code=status.HTTP_201_CREATED)
async def declare(
    graph: str, body: StitchIn, request: Request, principal: AdminPrincipal, database: DatabaseDep
) -> StitchOut:
    """Declare a stitch; it is active at once."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        connector = await _require_connector(request, session, g)
        return await declare_stitch(session, g, connector, body, created_by=principal.user_id)


@router.patch("/stitches/{stitch_id}")
async def change_stitch(
    graph: str, stitch_id: uuid.UUID, body: StitchPatch, _: AdminPrincipal, database: DatabaseDep
) -> StitchOut:
    """Rename a relationship stitch, or change whether queries may cross it."""
    async with database.session() as session:
        return await update_stitch(session, await get_graph(session, graph), stitch_id, body)


@router.delete("/stitches/{stitch_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_stitch(graph: str, stitch_id: uuid.UUID, _: AdminPrincipal, database: DatabaseDep) -> None:
    """Delete a stitch."""
    async with database.session() as session:
        await delete_stitch(session, await get_graph(session, graph), stitch_id)


# ── worlds ──────────────────────────────────────────────────────────────────


async def _world_out(session: AsyncSession, graph: Graph, world_name: str) -> WorldOut:
    world = await get_world(session, graph, world_name)
    view = await lens(session, graph, world)
    models = []
    for model, content in view.models:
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
    summary = await world_summary(session, graph, world)
    return WorldOut(
        **summary.model_dump(),
        lens=GlobalModelOut(models=models, stitches=view.stitches),
        counts=view.counts,
    )


@router.get("/worlds")
async def worlds(graph: str, _: CurrentPrincipal, database: DatabaseDep) -> list[WorldSummary]:
    """Every World in the Graph, by name; the default World is not listed."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return [await world_summary(session, g, w) for w in await list_worlds(session, g)]


@router.post("/worlds", status_code=status.HTTP_201_CREATED)
async def create_a_world(graph: str, body: WorldIn, _: AdminPrincipal, database: DatabaseDep) -> WorldOut:
    """Create a World: the models it sees and the types it hides."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        world = await create_world(session, g, body)
        return await _world_out(session, g, world.name)


@router.get("/worlds/{world}")
async def world(graph: str, world: str, _: CurrentPrincipal, database: DatabaseDep) -> WorldOut:
    """A World with its Lens on the global model."""
    async with database.session() as session:
        return await _world_out(session, await get_graph(session, graph), world)


@router.patch("/worlds/{world}")
async def change_world(graph: str, world: str, body: WorldPatch, _: AdminPrincipal, database: DatabaseDep) -> WorldOut:
    """Rename a World, or change what it sees or hides."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        changed = await update_world(session, g, world, body)
        return await _world_out(session, g, changed.name)


@router.delete("/worlds/{world}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_world(graph: str, world: str, _: AdminPrincipal, database: DatabaseDep) -> None:
    """Delete a World."""
    async with database.session() as session:
        await delete_world(session, await get_graph(session, graph), world)


# ── guardrails ──────────────────────────────────────────────────────────────


@router.get("/guardrails")
async def guardrails(graph: str, _: CurrentPrincipal, database: DatabaseDep) -> list[GuardrailOut]:
    """Every guardrail of the Graph, with how many properties each matches."""
    async with database.session() as session:
        return await list_guardrails(session, await get_graph(session, graph))


@router.post("/guardrails", status_code=status.HTTP_201_CREATED)
async def create_a_guardrail(graph: str, body: GuardrailIn, _: AdminPrincipal, database: DatabaseDep) -> GuardrailOut:
    """Add a guardrail; it is in force at once, in every World."""
    async with database.session() as session:
        return await create_guardrail(session, await get_graph(session, graph), body)


@router.patch("/guardrails/{rail_id}")
async def change_guardrail(
    graph: str, rail_id: uuid.UUID, body: GuardrailPatch, _: AdminPrincipal, database: DatabaseDep
) -> GuardrailOut:
    """Rename a guardrail, or change its rule or target."""
    async with database.session() as session:
        return await update_guardrail(session, await get_graph(session, graph), rail_id, body)


@router.delete("/guardrails/{rail_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_guardrail(graph: str, rail_id: uuid.UUID, _: AdminPrincipal, database: DatabaseDep) -> None:
    """Delete a guardrail."""
    async with database.session() as session:
        await delete_guardrail(session, await get_graph(session, graph), rail_id)


# ── queries ─────────────────────────────────────────────────────────────────


@router.post("/query")
async def query(
    graph: str, body: QueryPlan, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> PlanResult:
    """Run a QueryPlan in its World, guardrails applied; the run is recorded, values left out."""
    caller = Caller(kind=CallerKind.API_KEY if principal.via == "api_key" else CallerKind.USER, id=principal.user_id)
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await run_plan(session, g, await _require_connector(request, session, g), body, caller=caller)


@router.post("/query/validate")
async def query_validate(graph: str, body: QueryPlan, _: CurrentPrincipal, database: DatabaseDep) -> list[PlanIssue]:
    """Every reason a QueryPlan cannot run; empty when it can. Nothing reaches the database."""
    async with database.session() as session:
        _, issues = await validate(session, await get_graph(session, graph), body)
        return issues


@router.post("/query/explain")
async def query_explain(
    graph: str, body: QueryPlan, request: Request, _: CurrentPrincipal, database: DatabaseDep
) -> Explained:
    """A QueryPlan's compiled query and the database's plan for it, normalised."""
    async with database.session() as session:
        g = await get_graph(session, graph)
        return await explain_plan(session, g, await _require_connector(request, session, g), body)


@router.get("/query-runs")
async def query_runs(
    graph: str, _: CurrentPrincipal, database: DatabaseDep, since: datetime | None = None, shape: str | None = None
) -> QueryLog:
    """The latest runs and the timings per shape; ``shape`` narrows to one shape hash."""
    async with database.session() as session:
        return await query_log(session, await get_graph(session, graph), since=since, shape=shape)
