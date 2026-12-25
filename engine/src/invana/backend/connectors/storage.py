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
bucket; it is made once, and the user's later pick is kept. It is the install's: its
row holds no settings and no keys, the pool opens it with the engine's own, and its owner
may rename, switch or delete it but never aim it elsewhere::

    await ensure_default_storage(session, box, user.id)   # None when nothing needed doing
"""

import uuid

from sqlalchemy import ForeignKey, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.connections import Connection, get_connection, install_prefix
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.core.config import Settings
from invana.backend.core.db import Base, HasTimestamps
from invana.backend.core.errors import Conflict, InvanaError, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.core.secrets import SecretBox

log = get_logger(__name__)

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


async def ensure_default_storage(session: AsyncSession, box: SecretBox, user_id: uuid.UUID) -> Connection | None:
    """Make and pick the user's default storage, the install's own, unless one is picked or one exists.

    An existing one with nothing picked means the user picked none, which is kept.
    """
    if await session.get(StorageSetting, user_id) is not None:
        return None
    held = select(Connection.id).where(
        Connection.owner_id == user_id, or_(Connection.name == DEFAULT, Connection.install_storage)
    )
    if (await session.scalars(held)).first() is not None:
        return None
    connection = Connection(
        name=DEFAULT, kind=KIND, owner_id=user_id, config={}, secrets=box.encrypt({}), install_storage=True
    )
    session.add(connection)
    await session.flush()
    session.add(StorageSetting(user_id=user_id, connection_id=connection.id))
    return connection


async def claim_install_storage(session: AsyncSession, box: SecretBox, settings: Settings) -> int:
    """Take back the default storage connections that hold a copy of the install's keys; how many were.

    Looks once at each ``s3`` connection from before ``install_storage`` was kept. One that holds the install's secret
    is its default when it has the default's name or the install's bucket, or is its owner's oldest such connection:
    the default was made at their first sign-in, and anything but the secret, which is never shown, may have been
    changed since, its address and key ID too. Its settings and keys are deleted, so it opens its owner's folder
    again; what it was aimed at is logged.
    """
    rows = await session.scalars(
        select(Connection)
        .where(Connection.install_storage.is_(None))
        .order_by(Connection.created_at, Connection.id)
        .with_for_update()
    )
    claimed, first = 0, set[uuid.UUID]()
    for connection in rows:
        config = connection.config
        try:
            secret = box.decrypt(connection.secrets).get("secret_access_key")
        except InvanaError:  # from another encryption key: it stays closed until it can be read
            continue
        connection.install_storage = False
        if secret != settings.storage_secret_key.get_secret_value():
            continue
        oldest = connection.owner_id not in first
        first.add(connection.owner_id)
        if not (oldest or connection.name == DEFAULT or config.get("bucket") == settings.storage_bucket):
            continue
        own = install_prefix(connection.owner_id)
        if config.get("bucket") != settings.storage_bucket or (config.get("prefix") or "").strip("/") != own:
            log.warning(
                "install_storage_was_aimed_elsewhere",
                connection_id=str(connection.id),
                owner_id=str(connection.owner_id),
                bucket=config.get("bucket"),
                prefix=config.get("prefix"),
            )
        connection.config, connection.secrets = {}, box.encrypt({})
        connection.install_storage = True
        claimed += 1
    return claimed
