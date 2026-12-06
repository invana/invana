"""Where Invana keeps a person's own files: an ``s3`` connection of theirs they pick as storage.

Uploads land there, under the connection's prefix, through that connection's
own file tools, guarded for the person acting, so its switches govern
uploading, downloading and discarding::

    await set_storage(session, user.id, connection.id)
    files = await storage(session, pool, principal, record)       # StorageNotSet until one is picked
    await files.create_file(f"loads/{load_id}/airports.csv", chunks)
    async for chunk in files.read_file(f"loads/{load_id}/airports.csv"): ...

A connection deleted while it is storage leaves none picked. Every user has a
default from their first sign-in, the bundled RustFS unless ``INVANA_STORAGE_*``
names another store, under their own prefix ``users/<user id>`` of the shared
bucket; it is made once, and the user's later pick is kept::

    await ensure_default_storage(session, box, settings, user.id)   # None when nothing needed doing
"""

import uuid

from sqlalchemy import ForeignKey, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.connections import Connection, create_connection, get_connection
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.core.config import Settings
from invana.backend.core.db import Base, HasTimestamps
from invana.backend.core.errors import Conflict, ValidationFailed
from invana.backend.core.secrets import SecretBox

KIND = "s3"  # the connection kind that can be storage
DEFAULT = "invana-storage"  # the connection a deployment starts with


class StorageNotSet(Conflict):
    """Nothing is picked as storage, so nothing can be uploaded."""

    code = "storage.not_set"


class StorageSetting(HasTimestamps, Base):
    """A user's storage connection: one row, or none while nothing is picked."""

    __tablename__ = "storage"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"))


async def storage_connection(session: AsyncSession, user_id: uuid.UUID) -> Connection | None:
    """The connection the user picked as storage, or ``None``."""
    setting = await session.get(StorageSetting, user_id)
    return None if setting is None else await session.get(Connection, setting.connection_id)


async def set_storage(session: AsyncSession, user_id: uuid.UUID, connection_id: uuid.UUID | None) -> None:
    """Pick one of the user's ``s3`` connections as storage, or ``None`` to pick none."""
    setting = await session.get(StorageSetting, user_id)
    if connection_id is None:
        if setting is not None:
            await session.delete(setting)
        return
    connection = await get_connection(session, connection_id, user_id)
    if connection.kind != KIND:
        raise ValidationFailed(f"{connection.name} is a {connection.kind} connection; storage is an {KIND} one.")
    if setting is None:
        session.add(StorageSetting(user_id=user_id, connection_id=connection_id))
    else:
        setting.connection_id = connection_id


async def storage_choices(session: AsyncSession, user_id: uuid.UUID) -> list[Connection]:
    """The user's connections that can be storage, by name."""
    return list(
        await session.scalars(
            select(Connection).where(Connection.kind == KIND, Connection.owner_id == user_id).order_by(Connection.name)
        )
    )


async def storage(
    session: AsyncSession, pool: ConnectorPool, principal: Principal, record: CallRecord | None = None
) -> Guarded:
    """The caller's storage connection, every call checked against its switches; ``StorageNotSet`` without one."""
    connection = await storage_connection(session, principal.user_id)
    if connection is None:
        raise StorageNotSet("No connection is picked as storage; pick one in Settings.")
    return await pool.guarded(connection, principal, record)


def default_prefix(user_id: uuid.UUID) -> str:
    """The user's own prefix in the shared default bucket, so no two people's default storage lists the same files."""
    return f"users/{user_id}"


async def ensure_default_storage(
    session: AsyncSession, box: SecretBox, settings: Settings, user_id: uuid.UUID
) -> Connection | None:
    """Make and pick the user's default storage from ``INVANA_STORAGE_*``, unless one is picked or one exists.

    An existing ``invana-storage`` with nothing picked means the user picked none, which is kept.
    """
    if await session.get(StorageSetting, user_id) is not None:
        return None
    named = select(Connection).where(Connection.name == DEFAULT, Connection.owner_id == user_id)
    if await session.scalar(named) is not None:
        return None
    values = {
        "bucket": settings.storage_bucket,
        "prefix": default_prefix(user_id),
        "endpoint_url": settings.storage_url or None,
        "access_key_id": settings.storage_access_key,
        "secret_access_key": settings.storage_secret_key.get_secret_value(),
    }
    connection = await create_connection(session, box, name=DEFAULT, kind=KIND, values=values, owner_id=user_id)
    session.add(StorageSetting(user_id=user_id, connection_id=connection.id))
    return connection
