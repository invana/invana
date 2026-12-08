"""Page sets and their fetches, kept in the connection's own folder, and what routes and proposals do with them.

The folder (``connector.folder``, in the owner's storage) holds ``page-sets.json`` and, per fetch,
``<page set>/<fetch id>/`` with ``fetch.json`` and one ``<type>.jsonl`` per node and edge type. A page set's datasets
are its last settled fetch's, named ``<page set>/<type>``; an earlier fetch's are ``<page set>@<fetch id>/<type>``.
A page set keeps its last ``KEEP`` fetches, and every fetch a load read (its ``read_as``)::

    made = await create_set(session, web, principal, PageSetIn(...))       # its fit checked against the model
    record = await start_fetch(session, database, connection, web, principal, "competitors")  # a task settles it
    found = await fetches(await web.connector.folder.files(), "competitors")

The model is read here, where there is a session; the connector only calls the service and writes what it read.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.datasets.files import FileConnector
from invana.backend.core.db import Database
from invana.backend.core.errors import Conflict, InvanaError, NotFound, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.graphdata.loads import read_from
from invana.backend.graphs.graphs import get_graph
from invana.backend.ontology.models.store import active_version, get_model, version_view
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from invana_web.shape import PageSetFit, Plan, plan

if TYPE_CHECKING:
    from invana_web.pages.connector import WebPagesConnector

log = get_logger(__name__)

SETS = "page-sets.json"
KEEP = 10  # fetches a page set keeps
NAME = r"^[a-z0-9][a-z0-9_-]{0,62}$"
_running: set[tuple[uuid.UUID, str]] = set()  # (connection, page set) with a fetch running in this process


class PageSetBusy(Conflict):
    """A fetch of this page set is running."""

    code = "fetch.busy"


class ModelChanged(Conflict):
    """A type the page set fits is gone from its model's active version."""

    code = "page_set.model_changed"


class PageSetIn(BaseModel):
    """A page set: where its pages come from (exactly one source), how many, and the model they fit."""

    name: str = Field(pattern=NAME)
    urls: list[str] = Field(default=[], max_length=500)
    crawl_root: str | None = None
    crawl_depth: int = Field(default=1, ge=0, le=3)
    queries: list[str] = Field(default=[], max_length=20)
    results_per_query: int = Field(default=10, ge=1, le=20)
    page_limit: int = Field(default=50, ge=1, le=500)
    fit: PageSetFit

    @model_validator(mode="after")
    def _one_source(self) -> PageSetIn:
        if sum(bool(s) for s in (self.urls, self.crawl_root, self.queries)) != 1:
            raise ValueError("A page set reads exactly one of urls, crawl_root or queries.")
        return self


class PageSetPatch(BaseModel):
    """What to change on a page set; a field left out stays."""

    urls: list[str] | None = None
    crawl_root: str | None = None
    crawl_depth: int | None = Field(default=None, ge=0, le=3)
    queries: list[str] | None = None
    results_per_query: int | None = Field(default=None, ge=1, le=20)
    page_limit: int | None = Field(default=None, ge=1, le=500)
    fit: PageSetFit | None = None


class PageSet(PageSetIn):
    """A saved page set."""

    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class DatasetRecord(BaseModel):
    """One node or edge type's rows in a fetch."""

    type: str
    kind: Literal["node", "edge"]
    rows: int
    no_key: int = 0
    conflicts: int = 0
    fields: list[dict[str, str]] = []  # [{name, type}]


class FetchRecord(BaseModel):
    """One fetch of a page set, as ``fetch.json`` keeps it."""

    id: str
    page_set: str
    model: str
    version_id: str | None = None
    state: Literal["running", "done", "partly", "failed"]
    reason: str | None = None  # why it failed, when it did
    pages_read: int = 0
    pages_failed: int = 0
    datasets: list[DatasetRecord] = []
    failures: list[dict[str, str]] = []  # up to 500 {url, reason}
    hashes: dict[str, str] = {}  # the service's hash of each page read
    started_by: uuid.UUID
    started_at: datetime
    settled_at: datetime | None = None

    @property
    def settled(self) -> bool:
        return self.state in ("done", "partly")


async def _one(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def put(store: FileConnector, path: str, data: bytes) -> None:
    """Write ``path`` whole, made or replaced."""
    try:
        await store.create_file(path, _one(data))
    except Conflict:
        await store.replace_file(path, _one(data))


async def get(store: FileConnector, path: str) -> bytes | None:
    """``path`` whole, or None when it is not there."""
    try:
        return b"".join([chunk async for chunk in store.read_file(path)])
    except NotFound:
        return None


async def read_sets(store: FileConnector) -> dict[str, PageSet]:
    """The connection's page sets, by name."""
    found = await get(store, SETS)
    return {s["name"]: PageSet.model_validate(s) for s in json.loads(found)} if found else {}


async def save_sets(store: FileConnector, sets: dict[str, PageSet]) -> None:
    await put(store, SETS, json.dumps([s.model_dump(mode="json") for s in sets.values()], indent=1).encode())


async def fetches(store: FileConnector, name: str) -> list[FetchRecord]:
    """A page set's fetches, newest first."""
    names, _ = await store.file_names()
    found = []
    for path in names:
        if path.startswith(f"{name}/") and path.endswith("/fetch.json") and path.count("/") == 2:
            data = await get(store, path)
            if data:
                found.append(FetchRecord.model_validate_json(data))
    return sorted(found, key=lambda r: r.started_at, reverse=True)


async def save_fetch(store: FileConnector, record: FetchRecord) -> None:
    await put(store, f"{record.page_set}/{record.id}/fetch.json", record.model_dump_json(indent=1).encode())


async def forget(store: FileConnector, name: str, keep: set[str] | None = None) -> None:
    """Delete a page set's fetches but those in ``keep`` (all, when None)."""
    names, _ = await store.file_names()
    for path in names:
        parts = path.split("/")
        if len(parts) == 3 and parts[0] == name and (keep is None or parts[1] not in keep):
            try:
                await store.delete_file(path)
            except InvanaError as error:
                log.warning("web_fetch_not_deleted", path=path, error=error.detail)


async def read_by_loads(database: Database, connection: Connection, name: str) -> set[str]:
    """The fetches of page set ``name`` a load read: the ``@<fetch>`` of every ``read_as`` of the connection's loads."""
    async with database.session() as session:
        read = await read_from(session, connection.id)
    return {head.partition("@")[2] for head, _, _ in (r.partition("/") for r in read) if head.startswith(f"{name}@")}


async def plan_of(session: AsyncSession, principal: Principal, fit: PageSetFit) -> tuple[Plan, str]:
    """The fit read against its model's active version, and that version's id; ``ValidationFailed`` says why not."""
    if not fit.graph:
        raise ValidationFailed("Name the Graph the page set's model is in.")
    graph = await get_graph(session, fit.graph, principal.user_id)
    model = await get_model(session, graph, fit.model)
    active = await active_version(session, model)
    if active is None:
        raise ValidationFailed(f"{model.name} has no active version; publish it before fitting pages to it.")
    return plan(await version_view(session, active), model.name, fit), str(active.id)


def web(guarded: Guarded) -> WebPagesConnector:
    """The Web pages connector behind ``guarded``; ``ValidationFailed`` for another kind."""
    from invana_web.pages.connector import WebPagesConnector  # noqa: PLC0415 - the connector imports this module

    if not isinstance(guarded.connector, WebPagesConnector):
        raise ValidationFailed(f"{guarded.access.connection_name} is not a Web pages connection.")
    return guarded.connector


async def create_set(session: AsyncSession, guarded: Guarded, principal: Principal, body: PageSetIn) -> PageSet:
    """Save a new page set, its fit checked against its model."""
    store = await web(guarded).folder_files()
    sets = await read_sets(store)
    if body.name in sets:
        raise Conflict(f"{guarded.access.connection_name} already has a page set named {body.name}.")
    await plan_of(session, principal, body.fit)
    now = datetime.now(UTC)
    sets[body.name] = made = PageSet(**body.model_dump(), created_by=principal.user_id, created_at=now, updated_at=now)
    await save_sets(store, sets)
    return made


async def change_set(
    session: AsyncSession, guarded: Guarded, principal: Principal, name: str, patch: PageSetPatch
) -> PageSet:
    """Change a page set; a change of source replaces the old one."""
    store = await web(guarded).folder_files()
    sets = await read_sets(store)
    if name not in sets:
        raise NotFound(f"{guarded.access.connection_name} has no page set {name}.")
    changes = patch.model_dump(exclude_unset=True)
    if {"urls", "crawl_root", "queries"} & changes.keys():
        changes = {"urls": [], "crawl_root": None, "queries": []} | changes
    merged = PageSetIn.model_validate(sets[name].model_dump(include=set(PageSetIn.model_fields)) | changes)
    await plan_of(session, principal, merged.fit)
    sets[name] = changed = PageSet(
        **merged.model_dump(),
        created_by=sets[name].created_by,
        created_at=sets[name].created_at,
        updated_at=datetime.now(UTC),
    )
    await save_sets(store, sets)
    return changed


async def delete_set(guarded: Guarded, name: str) -> None:
    """Delete a page set and its fetches."""
    store = await web(guarded).folder_files()
    sets = await read_sets(store)
    if sets.pop(name, None) is None:
        raise NotFound(f"{guarded.access.connection_name} has no page set {name}.")
    await save_sets(store, sets)
    await forget(store, name)


async def start_fetch(
    session: AsyncSession, database: Database, connection: Connection, guarded: Guarded, principal: Principal, name: str
) -> FetchRecord:
    """Start a fetch of ``name`` as ``principal``: its tool asked for now, its model read now, a task settling it.
    Once it settles, its page set keeps its last ``KEEP`` fetches and every fetch a load read."""
    from invana_web.pages.connector import FETCH_PAGES  # noqa: PLC0415 - the connector imports this module

    connector = web(guarded)
    guarded.access.require(FETCH_PAGES)
    store = await connector.folder_files()
    sets = await read_sets(store)
    if name not in sets:
        raise NotFound(f"{guarded.access.connection_name} has no page set {name}.")
    if (connection.id, name) in _running:
        raise PageSetBusy(f"A fetch of {name} is running; wait for it to settle.")
    try:
        p, version = await plan_of(session, principal, sets[name].fit)
    except ValidationFailed as error:
        raise ModelChanged(f"{name} no longer fits its model: {error.detail}") from None
    record = FetchRecord(
        id=str(uuid.uuid7()),
        page_set=name,
        model=p.model,
        version_id=version,
        state="running",
        started_by=principal.user_id,
        started_at=datetime.now(UTC),
    )
    await save_fetch(store, record)
    _running.add((connection.id, name))

    async def run() -> None:
        try:
            await guarded.fetch_pages(sets[name], p, record)
        except Exception as error:  # the fetch settles failed with its reason; nothing is left running
            detail = error.detail if isinstance(error, InvanaError) else str(error)
            log.warning("web_fetch_failed", page_set=name, error=detail)
            failed = record.model_copy(update={"state": "failed", "reason": detail, "settled_at": datetime.now(UTC)})
            await save_fetch(store, failed)
        finally:
            _running.discard((connection.id, name))
            kept = {r.id for r in (await fetches(store, name))[:KEEP]} | await read_by_loads(database, connection, name)
            await forget(store, name, kept)

    _tasks.add(task := asyncio.create_task(run()))
    task.add_done_callback(_tasks.discard)
    return record


_tasks: set[asyncio.Task[None]] = set()


async def wait_fetches() -> None:
    """Wait for every fetch this process is running; tests settle on it."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


def json_type(value: Any) -> str:
    """A value's JSON type name, as a file's fields are typed."""
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "string"


def fields_of(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The fields of ``rows`` in first-seen order, each typed by its first value that is not null."""
    found: dict[str, str] = {}
    for row in rows:
        for name, value in row.items():
            if name not in found and value is not None:
                found[name] = json_type(value)
    return [{"name": n, "type": t} for n, t in found.items()]
