"""``/api/graphs/{graph}/…``: Graph Data, a model's records and the loads that write them.

Anyone signed in may call these routes; what each may do is the connections'
tool switches, checked by the guard as the person acting (an analyst lacks
``create_files`` and ``create_records`` by default, so cannot load). Every route
calls ``invana.backend.graphdata`` and nothing else.

An upload is the file itself as the request body, streamed into storage:
``POST …/loads/upload?model=Air&type=Airport&name=airports.csv``. A load from a
connection's dataset is JSON on ``POST …/loads``. A run and an undo answer 202 at
once; ``GET …/loads/{id}`` shows their ``progress``. A fix and an add are drafts
made from rows typed by hand (``POST …/records/fix`` · ``…/records/add``), then
previewed and run through the same ``…/loads/{id}`` routes; so is a merge
(``POST …/records/merge``), whose preview is a ``MergePreview``.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep, call_record
from invana.backend.access.identity.models import Principal
from invana.backend.core.db import utcnow
from invana.backend.core.errors import ValidationFailed
from invana.backend.graphdata.check import HandRow, Mapping
from invana.backend.graphdata.errors import TooLarge
from invana.backend.graphdata.hand import add_records, fix_records
from invana.backend.graphdata.loads import (
    Load,
    LoadsCounts,
    LoadsSummary,
    LoadState,
    RecordKind,
    get_load,
    list_loads,
    load_filters,
    loads_counts,
    loads_summary,
)
from invana.backend.graphdata.log import ChangeRow, RefusalRow, load_changes, load_file, load_refusals, refusals_csv
from invana.backend.graphdata.merge import MergePreview, merge_records
from invana.backend.graphdata.records import (
    EdgeTypeCount,
    ModelCounts,
    Record,
    RecordEvent,
    RecordPage,
    TypeCount,
    WorldPreview,
    edge_type_counts,
    get_record,
    list_records,
    model_counts,
    preview_world,
    record_counts,
    record_history,
)
from invana.backend.graphdata.run import (
    Acting,
    LoadPreview,
    LoadView,
    create_load,
    discard_load,
    load_views,
    map_load,
    preview_load,
    run_load,
)
from invana.backend.graphdata.undo import UndoPreview, preview_undo, undo_load
from invana.backend.graphs.graphs import Graph, get_graph
from invana.backend.ontology.scope.world import WorldIn

router = APIRouter(prefix="/api/graphs/{graph}", tags=["graph data"])

SUMMARY_DAYS = 7  # the Loads tiles' window when none is asked for


class LoadsPage(BaseModel):
    """A page of loads, newest first."""

    loads: list[LoadView]
    next: uuid.UUID | None  # the load to read after; null on the last page


class SourceIn(BaseModel):
    """A connection's dataset to load."""

    connection: str  # the connection's name
    dataset: str


class LoadIn(BaseModel):
    """A load from a connection's dataset."""

    model: str
    type: str
    source: SourceIn
    mapping: Mapping | None = None  # null: suggested by column name


class HandIn(BaseModel):
    """Records typed by hand, and why."""

    rows: list[HandRow]
    note: str | None = None


class MergeIn(BaseModel):
    """Records merged into one survivor, and why."""

    model_config = ConfigDict(populate_by_name=True)

    into: Any  # the survivor's key
    from_: list[Any] = Field(alias="from")  # the keys merged into it, 1 to 9
    keep: dict[str, Any] = {}  # property → the key of the record whose value the survivor keeps
    note: str | None = None


class MappingIn(BaseModel):
    """A draft's new mapping."""

    mapping: Mapping


class ChangesPage(BaseModel):
    """A page of a load's changes, in write order."""

    changes: list[ChangeRow]
    next: int | None


class RefusalsPage(BaseModel):
    """A page of a load's refusals, in row order."""

    refusals: list[RefusalRow]
    next: int | None


def _acting(request: Request, session: AsyncSession, principal: Principal) -> Acting:
    state = request.app.state
    return Acting(session, state.connector_pool, principal, state.settings, call_record(request))


async def _one(session: AsyncSession, load: Load) -> LoadView:
    return (await load_views(session, [load]))[0]


async def _load(session: AsyncSession, graph: str, load_id: uuid.UUID, principal: Principal) -> tuple[Graph, Load]:
    g = await get_graph(session, graph, principal.user_id)
    return g, await get_load(session, g, load_id)


async def _primed(chunks: AsyncIterator[Any]) -> AsyncIterator[Any]:
    """``chunks`` with its first item read now, so a refusal answers as an error before the response starts."""
    first = await anext(chunks, None)

    async def rest() -> AsyncIterator[Any]:
        if first is not None:
            yield first
        async for chunk in chunks:
            yield chunk

    return rest()


# ── loads ──


@router.post(
    "/loads/upload",
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload(
    graph: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    model: str,
    type_: Annotated[str, Query(alias="type")],
    name: str,
) -> LoadView:
    """A draft load of the file in the body (CSV, JSON or JSON Lines), kept in storage; its suggested mapping."""
    limit = request.app.state.settings.load_max_bytes
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > limit:
        raise TooLarge(f"The file is over {limit:,} bytes.")
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        acting = _acting(request, session, principal)
        load = await create_load(acting, g, model=model, type=type_, file=(name, request.stream()))
        return await _one(session, load)


@router.post("/loads", status_code=status.HTTP_201_CREATED)
async def create(
    graph: str, body: LoadIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> LoadView:
    """A draft load of a connection's dataset; its mapping, as given or suggested."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        acting = _acting(request, session, principal)
        load = await create_load(
            acting,
            g,
            model=body.model,
            type=body.type,
            source=(body.source.connection, body.source.dataset),
            mapping=body.mapping,
        )
        return await _one(session, load)


@router.get("/loads")
async def loads(
    graph: str,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    model: str | None = None,
    type_: Annotated[str | None, Query(alias="type")] = None,
    by: str | None = None,
    state: LoadState | None = None,
    q: str | None = None,
    after: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> LoadsPage:
    """The Graph's loads, newest first; ``model``, ``type`` and ``by`` (a username) are names."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        filters = await load_filters(session, g, model=model, type=type_, by=by)
        if filters is None:
            return LoadsPage(loads=[], next=None)
        found_loads = await list_loads(
            session,
            g,
            **filters,
            state=state,
            q=q,
            after=after,
            limit=limit + 1,
        )
        page = found_loads[:limit]
        return LoadsPage(loads=await load_views(session, page), next=page[-1].id if len(found_loads) > limit else None)


@router.get("/loads/summary")
async def summary(
    graph: str, principal: CurrentPrincipal, database: DatabaseDep, since: datetime | None = None
) -> LoadsSummary:
    """The Loads tiles: what loads made since ``since`` did (the last seven days when not given)."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await loads_summary(session, g, since=since or utcnow() - timedelta(days=SUMMARY_DAYS))


@router.get("/loads/counts")
async def counts(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> LoadsCounts:
    """How many loads the Graph has: in all, per model and per state."""
    async with database.session() as session:
        return await loads_counts(session, await get_graph(session, graph, principal.user_id))


@router.get("/loads/{load_id}")
async def one_load(graph: str, load_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> LoadView:
    """One load, with its ``progress`` while it runs."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        return await _one(session, load)


@router.patch("/loads/{load_id}")
async def remap(
    graph: str,
    load_id: uuid.UUID,
    body: MappingIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
) -> LoadView:
    """Change a draft's mapping; its preview is cleared."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        await map_load(_acting(request, session, principal), load, body.mapping)
        return await _one(session, load)


@router.delete("/loads/{load_id}", status_code=status.HTTP_204_NO_CONTENT)
async def discard(
    graph: str, load_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> Response:
    """Drop a draft and its upload."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        await discard_load(_acting(request, session, principal), load)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/loads/{load_id}/preview")
async def preview(
    graph: str, load_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> LoadPreview | MergePreview:
    """What the load would write, every row checked, or what a merge would do; nothing written."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        return await preview_load(_acting(request, session, principal), load)


@router.post("/loads/{load_id}/run", status_code=status.HTTP_202_ACCEPTED)
async def run(
    graph: str, load_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> LoadView:
    """Start writing the draft; it answers at once, ``running``."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        await run_load(_acting(request, session, principal), load)
        return await _one(session, load)


@router.get("/loads/{load_id}/changes")
async def changes(
    graph: str,
    load_id: uuid.UUID,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    q: str | None = None,
    kind: RecordKind | None = None,
    property_: Annotated[str | None, Query(alias="property")] = None,
    after: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ChangesPage:
    """The values the load wrote, each with the value before it, in write order."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        found = await load_changes(session, load, q=q, kind=kind, property=property_, after=after, limit=limit + 1)
        page = found[:limit]
        return ChangesPage(changes=page, next=page[-1].id if len(found) > limit else None)


@router.get("/loads/{load_id}/refusals")
async def refusals(
    graph: str,
    load_id: uuid.UUID,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    after: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RefusalsPage:
    """Why each refused row was kept out, in row order."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        found = await load_refusals(session, load, after=after, limit=limit + 1)
        page = found[:limit]
        return RefusalsPage(refusals=page, next=page[-1].id if len(found) > limit else None)


@router.get("/loads/{load_id}/refusals.csv", response_class=StreamingResponse)
async def refusals_file(
    graph: str, load_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep
) -> StreamingResponse:
    """The refused rows as CSV, with a ``reason`` column, to fix and load again."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        name = f"{load.source.rsplit('.', 1)[0]}-refused.csv"

    async def lines() -> AsyncIterator[str]:
        async with database.session() as session:
            _g, found = await _load(session, graph, load_id, principal)
            async for line in refusals_csv(session, found):
                yield line

    return StreamingResponse(
        lines(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/loads/{load_id}/file", response_class=StreamingResponse)
async def the_file(
    graph: str, load_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> StreamingResponse:
    """The file an upload load read, through storage as the person acting."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        name, chunks = await load_file(_acting(request, session, principal), load)
        body = await _primed(chunks)
    return StreamingResponse(
        body, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/loads/{load_id}/undo/preview")
async def undo_preview(
    graph: str, load_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> UndoPreview:
    """What undoing the load would do, read against the graph now; nothing changes."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        return await preview_undo(_acting(request, session, principal), load)


@router.post("/loads/{load_id}/undo", status_code=status.HTTP_202_ACCEPTED)
async def undo(
    graph: str, load_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> LoadView:
    """Start undoing the load; it answers at once with the undo load, ``running``."""
    async with database.session() as session:
        _g, load = await _load(session, graph, load_id, principal)
        undoing = await undo_load(_acting(request, session, principal), load)
        return await _one(session, undoing)


# ── records ──


def _where(where: list[str]) -> dict[str, str]:
    """``property:value`` pairs, each property once."""
    found: dict[str, str] = {}
    for pair in where:
        name, sep, value = pair.partition(":")
        if not sep or not name:
            raise ValidationFailed(f"{pair!r} is not property:value.")
        found[name] = value
    return found


@router.get("/records/counts")
async def record_totals(
    graph: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep, world: str | None = None
) -> list[TypeCount]:
    """How many records each node type holds inside ``world``, for the Records tree."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await record_counts(_acting(request, session, principal), g, world=world)


@router.get("/models/{model}/counts")
async def model_totals(
    graph: str, model: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ModelCounts:
    """A model's numbers for its page, counted together in the default World: its records per type and in all
    (nodes and edges), when they were counted, its active stitches and the Worlds that see it."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await model_counts(_acting(request, session, principal), g, model)


@router.post("/worlds/preview")
async def world_preview(
    graph: str, body: WorldIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> WorldPreview:
    """What a World as drafted would hold, for the World dialog: records per type, and a neighbourhood's seeds and
    members. It is checked as a save would check it (``world.invalid``); nothing is saved."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await preview_world(_acting(request, session, principal), g, body)


@router.get("/edges/counts")
async def edge_totals(
    graph: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep, world: str | None = None
) -> list[EdgeTypeCount]:
    """How many edges each edge type holds inside ``world``, for Explore's Model explorer."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await edge_type_counts(_acting(request, session, principal), g, world=world)


@router.get("/models/{model}/types/{type}/records")
async def records(
    graph: str,
    model: str,
    type_: Annotated[str, Path(alias="type")],
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    world: str | None = None,
    where: Annotated[list[str], Query()] = [],  # noqa: B006 - FastAPI reads a repeated query this way
    q: str | None = None,
    after: str | None = None,
    before: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RecordPage:
    """A type's records in key order, inside ``world``, with the total; ``where`` is ``property:value``, repeated."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await list_records(
            _acting(request, session, principal),
            g,
            model=model,
            type=type_,
            world=world,
            where=_where(where),
            q=q,
            after=after,
            before=before,
            limit=limit,
        )


@router.get("/models/{model}/types/{type}/records/{key}")
async def record(
    graph: str,
    model: str,
    type_: Annotated[str, Path(alias="type")],
    key: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    world: str | None = None,
) -> Record:
    """One record by its key: its values with who wrote each, its provenance and its edges."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await get_record(_acting(request, session, principal), g, model=model, type=type_, key=key, world=world)


@router.get("/models/{model}/types/{type}/records/{key}/history")
async def history(
    graph: str,
    model: str,
    type_: Annotated[str, Path(alias="type")],
    key: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    after: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[RecordEvent]:
    """Every load's write to the record, newest first."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        return await record_history(
            _acting(request, session, principal), g, model=model, type=type_, key=key, after=after, limit=limit
        )


@router.post("/models/{model}/types/{type}/records/fix", status_code=status.HTTP_201_CREATED)
async def fix(
    graph: str,
    model: str,
    type_: Annotated[str, Path(alias="type")],
    body: HandIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
) -> LoadView:
    """A draft that fixes the values typed into records that exist; preview and run it as any load."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        acting = _acting(request, session, principal)
        load = await fix_records(acting, g, model=model, type=type_, rows=body.rows, note=body.note)
        return await _one(session, load)


@router.post("/models/{model}/types/{type}/records/add", status_code=status.HTTP_201_CREATED)
async def add(
    graph: str,
    model: str,
    type_: Annotated[str, Path(alias="type")],
    body: HandIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
) -> LoadView:
    """A draft that adds the records typed; preview and run it as any load."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        acting = _acting(request, session, principal)
        load = await add_records(acting, g, model=model, type=type_, rows=body.rows, note=body.note)
        return await _one(session, load)


@router.post("/models/{model}/types/{type}/records/merge", status_code=status.HTTP_201_CREATED)
async def merge(
    graph: str,
    model: str,
    type_: Annotated[str, Path(alias="type")],
    body: MergeIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
) -> LoadView:
    """A draft that merges records into one survivor; preview and run it as any load."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        load = await merge_records(
            _acting(request, session, principal),
            g,
            model=model,
            type=type_,
            into=body.into,
            from_=body.from_,
            keep=body.keep,
            note=body.note,
        )
        return await _one(session, load)
