"""The storage connection: where Invana keeps its own files, such as uploads.

Anyone signed in reads which connection is storage and the ``s3`` connections
that could be; admins pick one, or none, recorded as ``storage_changed``. Who may
upload, download or discard is the storage connection's own file tools.
"""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from invana.api.auth.deps import AdminPrincipal, CurrentPrincipal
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
    """The storage connection, or null, and the connections an admin may pick."""

    connection: StorageConnection | None
    choices: list[StorageConnection]


class StorageIn(BaseModel):
    """The connection to keep files in; null for none."""

    connection_id: uuid.UUID | None


def _one(connection: Connection) -> StorageConnection:
    return StorageConnection(id=connection.id, name=connection.name)


@router.get("/api/storage")
async def get_storage(_: CurrentPrincipal, database: DatabaseDep) -> StorageOut:
    """Which connection is storage, and every ``s3`` connection that could be."""
    async with database.session() as session:
        picked = await storage_connection(session)
        choices = await storage_choices(session)
    return StorageOut(connection=_one(picked) if picked else None, choices=[_one(c) for c in choices])


@router.put("/api/storage")
async def put_storage(
    body: StorageIn,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> StorageOut:
    """Pick an ``s3`` connection as storage, or none."""
    async with database.session() as session:
        await set_storage(session, body.connection_id, principal.user_id)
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
