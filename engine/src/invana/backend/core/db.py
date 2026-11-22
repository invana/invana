"""The app database: Postgres through SQLAlchemy's async engine.

One ``Database`` per process holds the engine and its session factory. Every
model extends ``Base``, whose naming convention gives every index, key and
constraint a predictable name in migrations::

    async with database.session() as session:
        session.add(thing)
    # committed here; rolled back if the block raised

Table conventions: plural snake_case names, a UUIDv7 ``id`` primary key
(``HasId``), and ``created_at`` / ``updated_at`` as ``timestamptz`` in UTC
(``HasCreatedAt``, ``HasTimestamps``). ``str`` columns are ``text`` and
``datetime`` columns are ``timestamptz`` unless a model says otherwise::

    class Graph(HasId, HasTimestamps, Base):
        __tablename__ = "graphs"
        name: Mapped[str] = mapped_column(unique=True)
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from sqlalchemy import DateTime, MetaData, Text, Uuid, func, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from invana.backend.core.config import Settings

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

CONNECT_TIMEOUT_SECONDS = 5


def utcnow() -> datetime:
    """The current time, timezone-aware, in UTC."""
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """The declarative base every model extends."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {  # noqa: RUF012 — SQLAlchemy reads it as a class attribute
        str: Text(),
        datetime: DateTime(timezone=True),
        uuid.UUID: Uuid(),
    }


class HasId:
    """A UUIDv7 primary key, so ids sort by creation time."""

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7, sort_order=-100)


class HasCreatedAt:
    """When the row was written, set by the database."""

    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), sort_order=100)


class HasTimestamps(HasCreatedAt):
    """``created_at`` plus ``updated_at``, which moves on every update."""

    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utcnow, sort_order=101)


class Database:
    """One async engine and the sessions it hands out.

    Creating a ``Database`` opens no connection; the first session or ``ping``
    does. Call ``dispose`` on shutdown to close the pool.
    """

    def __init__(self, settings: Settings) -> None:
        self.engine: AsyncEngine = create_async_engine(
            settings.database_url,
            pool_size=settings.database_pool_size,
            pool_pre_ping=True,
            connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
        )
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Yield a session that commits when the block ends and rolls back if it raises."""
        async with self._sessions() as session:
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def ping(self) -> bool:
        """Return whether the database answers ``SELECT 1``."""
        try:
            async with self.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except OSError, SQLAlchemyError:
            return False
        return True

    async def dispose(self) -> None:
        """Close every pooled connection."""
        await self.engine.dispose()
