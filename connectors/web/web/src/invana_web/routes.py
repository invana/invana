"""The page set routes of a Web pages connection, registered through ``invana.extensions``.

    GET    /api/connections/{id}/page-sets                   the page sets, each with its shape and last fetch
    POST   /api/connections/{id}/page-sets                   make one (201)
    PATCH  /api/connections/{id}/page-sets/{name}            change one
    DELETE /api/connections/{id}/page-sets/{name}            delete one and its fetches (204)
    POST   /api/connections/{id}/page-sets/{name}/fetch      start a fetch (202); fetch.busy and
                                                             page_set.model_changed are 409
    GET    /api/connections/{id}/page-sets/{name}/fetches    its fetches, newest first

Every route is the connection owner's and reaches the connector through the guard as the person, so ``fetch_pages``
off on the connection refuses a fetch. Datasets and rows answer through the connection's ``/datasets`` and ``/rows``.
"""

import uuid
from typing import Any

from fastapi import APIRouter, FastAPI, Request, status
from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep, call_record
from invana.api.extensions import Services
from invana.backend.access.identity.models import Principal
from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.connectors.guard import Guarded
from invana.backend.core.db import Database
from pydantic import BaseModel

from invana_web.sets import (
    FetchRecord,
    PageSet,
    PageSetIn,
    PageSetPatch,
    change_set,
    create_set,
    delete_set,
    fetches,
    plan_of,
    read_sets,
    start_fetch,
    web,
)
from invana_web.shape import schema

router = APIRouter(prefix="/api/connections/{connection_id}/page-sets", tags=["web"])


class PageSetOut(PageSet):
    """A page set with the shape its pages are extracted into (null when it no longer fits) and its last fetch."""

    shape: dict[str, Any] | None
    last_fetch: FetchRecord | None


async def _web(
    request: Request, database: Database, connection_id: uuid.UUID, principal: Principal
) -> tuple[Connection, Guarded]:
    async with database.session() as session:
        connection = await get_connection(session, connection_id, principal.user_id)
    guarded = await request.app.state.connector_pool.guarded(connection, principal, call_record(request))
    web(guarded)
    return connection, guarded


async def _out(database: Database, principal: Principal, page_set: PageSet, history: list[FetchRecord]) -> PageSetOut:
    try:
        async with database.session() as session:
            p, _ = await plan_of(session, principal, page_set.fit)
        shape: dict[str, Any] | None = schema(p)
    except Exception:  # a fit that no longer holds is shown without its shape
        shape = None
    return PageSetOut(**page_set.model_dump(), shape=shape, last_fetch=history[0] if history else None)


@router.get("")
async def list_page_sets(
    connection_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> list[PageSetOut]:
    """The connection's page sets, each with its shape and last fetch."""
    _, guarded = await _web(request, database, connection_id, principal)
    store = await web(guarded).folder_files()
    return [await _out(database, principal, s, await fetches(store, n)) for n, s in (await read_sets(store)).items()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def make_page_set(
    connection_id: uuid.UUID, body: PageSetIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> PageSetOut:
    """Make a page set, its fit checked against its model's active version."""
    _, guarded = await _web(request, database, connection_id, principal)
    async with database.session() as session:
        made = await create_set(session, guarded, principal, body)
    return await _out(database, principal, made, [])


@router.patch("/{name}")
async def change_page_set(
    connection_id: uuid.UUID,
    name: str,
    body: PageSetPatch,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
) -> PageSetOut:
    """Change a page set."""
    _, guarded = await _web(request, database, connection_id, principal)
    async with database.session() as session:
        changed = await change_set(session, guarded, principal, name, body)
    return await _out(database, principal, changed, await fetches(await web(guarded).folder_files(), name))


@router.delete("/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_page_set(
    connection_id: uuid.UUID, name: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> None:
    """Delete a page set and its fetches."""
    _, guarded = await _web(request, database, connection_id, principal)
    await delete_set(guarded, name)


@router.post("/{name}/fetch", status_code=status.HTTP_202_ACCEPTED)
async def fetch_page_set(
    connection_id: uuid.UUID, name: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> FetchRecord:
    """Start a fetch of the page set; it answers at once, ``running``."""
    connection, guarded = await _web(request, database, connection_id, principal)
    async with database.session() as session:
        return await start_fetch(session, database, connection, guarded, principal, name)


class FetchesOut(BaseModel):
    fetches: list[FetchRecord]


@router.get("/{name}/fetches")
async def list_fetches(
    connection_id: uuid.UUID, name: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> FetchesOut:
    """The page set's fetches, newest first, with their datasets and failures."""
    _, guarded = await _web(request, database, connection_id, principal)
    return FetchesOut(fetches=await fetches(await web(guarded).folder_files(), name))


def register(app: FastAPI, services: Services) -> None:
    """Add the page set routes."""
    app.include_router(router)
