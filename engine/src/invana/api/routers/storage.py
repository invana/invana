"""The storage connection: where Invana keeps its own files, such as uploads.

A person reads which of their connections is storage and the ``s3`` connections
of theirs that could be, and picks one, or none, recorded as ``storage_changed``.
Whether uploads, downloads and discards are on is the storage connection's own
tool switches.
"""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep
from invana.backend.access.record.recorder import AccessAction
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.storage import set_storage, storage_choices, storage_connection

router = APIRouter(tags=["storage"])


class StorageConnection(BaseModel):
    """A connection that is, or could be, storage."""

    id: uuid.UUID
    name: str


class StorageOut(BaseModel):
    """The storage connection, or null, and the connections they may pick."""

    connection: StorageConnection | None
    choices: list[StorageConnection]


class StorageIn(BaseModel):
    """The connection to keep files in; null for none."""

    connection_id: uuid.UUID | None


def _one(connection: Connection) -> StorageConnection:
    return StorageConnection(id=connection.id, name=connection.name)


@router.get("/api/storage")
async def get_storage(principal: CurrentPrincipal, database: DatabaseDep) -> StorageOut:
    """Which connection is the caller's storage, and every ``s3`` connection of theirs that could be."""
    async with database.session() as session:
        picked = await storage_connection(session, principal.user_id)
        choices = await storage_choices(session, principal.user_id)
    return StorageOut(connection=_one(picked) if picked else None, choices=[_one(c) for c in choices])


@router.put("/api/storage")
async def put_storage(
    body: StorageIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> StorageOut:
    """Pick an ``s3`` connection as storage, or none."""
    async with database.session() as session:
        await set_storage(session, principal.user_id, body.connection_id)
    found = await get_storage(principal, database)
    await recorder.record(
        AccessAction.STORAGE_CHANGED,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={"connection": found.connection.name if found.connection else None},
    )
    return found
