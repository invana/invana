"""Alembic's entry point: runs revisions against the app database over asyncpg.

The URL comes from the Alembic configuration when ``alembic_config`` built it,
otherwise from Invana's settings, so a bare ``alembic`` command run from
``engine/`` reaches the same database.
"""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import invana.backend.models  # noqa: F401 — registers every table on Base.metadata
from invana.backend.core.config import get_settings
from invana.backend.core.db import Base

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    return config.get_main_option("sqlalchemy.url") or get_settings().database_url


def _include(obj: object, name: str | None, kind: str, reflected: bool, compare_to: object) -> bool:
    """Compare only the tables ``invana.backend.models`` declares: a table found in the database that Invana does
    not declare is left out.

    Another package keeps its own tables in the same database and migrates them in its own version table, so
    autogenerate and ``alembic check`` never propose dropping one; ``step_fields``' partitions, which the daily sweep
    makes and drops, are left out the same way. Dropping one of Invana's own tables is therefore written by hand.
    """
    return not (kind == "table" and reflected and compare_to is None)


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata, compare_type=True, include_object=_include
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_online() -> None:
    engine = create_async_engine(_url(), poolclass=NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_run_online())
