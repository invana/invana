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
    """Leave out ``step_fields``' partitions: the daily sweep makes and drops them, never a revision."""
    return not (kind == "table" and reflected and compare_to is None and (name or "").startswith("step_fields_"))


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
