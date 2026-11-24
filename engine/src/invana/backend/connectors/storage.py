"""Where Invana keeps its own files: an ``s3`` connection an admin picks as storage.

Uploads land there, under the connection's prefix, through that connection's
own file tools, guarded for the person acting, so its switches govern who may
upload, download or discard::

    await set_storage(session, connection.id, changed_by=admin.user_id)
    files = await storage(session, pool, principal, record)       # StorageNotSet until one is picked
    await files.create_file(f"loads/{load_id}/airports.csv", chunks)
    async for chunk in files.read_file(f"loads/{load_id}/airports.csv"): ...

A connection deleted while it is storage leaves none picked. Every deployment
has a default from its first start, the bundled RustFS unless ``INVANA_STORAGE_*``
names another store; it is made once, and an admin's later pick is kept::

    await ensure_default_storage(session, box, settings)   # on start; None when nothing needed doing
"""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, select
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
    """The storage connection: one row, or none while nothing is picked."""

    __tablename__ = "storage"
    __table_args__ = (CheckConstraint("id = 1", name="one_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)  # always 1
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"))
    changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


async def storage_connection(session: AsyncSession) -> Connection | None:
    """The connection picked as storage, or ``None``."""
    setting = await session.get(StorageSetting, 1)
    return None if setting is None else await session.get(Connection, setting.connection_id)


async def set_storage(session: AsyncSession, connection_id: uuid.UUID | None, changed_by: uuid.UUID) -> None:
    """Pick an ``s3`` connection as storage, or ``None`` to pick none."""
    setting = await session.get(StorageSetting, 1)
    if connection_id is None:
        if setting is not None:
            await session.delete(setting)
        return
    connection = await get_connection(session, connection_id)
    if connection.kind != KIND:
        raise ValidationFailed(f"{connection.name} is a {connection.kind} connection; storage is an {KIND} one.")
    if setting is None:
        session.add(StorageSetting(id=1, connection_id=connection_id, changed_by=changed_by))
    else:
        setting.connection_id, setting.changed_by = connection_id, changed_by


async def storage_choices(session: AsyncSession) -> list[Connection]:
    """Every connection that can be storage, by name."""
    return list(await session.scalars(select(Connection).where(Connection.kind == KIND).order_by(Connection.name)))


async def storage(
    session: AsyncSession, pool: ConnectorPool, principal: Principal, record: CallRecord | None = None
) -> Guarded:
    """The storage connection, every call checked against ``principal``'s role; ``StorageNotSet`` without one."""
    connection = await storage_connection(session)
    if connection is None:
        raise StorageNotSet("No connection is picked as storage; an admin picks one in Settings.")
    return await pool.guarded(connection, principal, record)


async def ensure_default_storage(session: AsyncSession, box: SecretBox, settings: Settings) -> Connection | None:
    """Make and pick the default storage from ``INVANA_STORAGE_*``, unless one is picked or ``invana-storage`` exists.

    An existing ``invana-storage`` with nothing picked means an admin picked none, which is kept.
    """
    if await session.get(StorageSetting, 1) is not None:
        return None
    if await session.scalar(select(Connection).where(Connection.name == DEFAULT)) is not None:
        return None
    values = {
        "bucket": settings.storage_bucket,
        "endpoint_url": settings.storage_url or None,
        "access_key_id": settings.storage_access_key,
        "secret_access_key": settings.storage_secret_key.get_secret_value(),
    }
    connection = await create_connection(session, box, name=DEFAULT, kind=KIND, values=values)
    session.add(StorageSetting(id=1, connection_id=connection.id))
    return connection
