"""The migration to owners without roles keeps what the old rows meant."""

import asyncio
import json
import os

import asyncpg
from alembic import command
from sqlalchemy import make_url

from invana.backend.core.config import DEV_DATABASE_URL, Settings
from invana.backend.core.migrations import alembic_config

SCRATCH = "invana_migration_scratch"
BEFORE = "2f6a9c1d8e35"  # the revision before roles went


async def _server(sql: str | None = None, database: str = "postgres") -> asyncpg.Connection:
    server = make_url(os.environ.get("INVANA_DATABASE_URL", DEV_DATABASE_URL))
    connection = await asyncpg.connect(
        host=server.host, port=server.port, user=server.username, password=server.password, database=database
    )
    if sql:
        await connection.execute(sql)
    return connection


def test_an_old_admin_becomes_a_platform_admin_and_every_row_gets_an_owner() -> None:
    server = make_url(os.environ.get("INVANA_DATABASE_URL", DEV_DATABASE_URL))
    url = server.set(database=SCRATCH).render_as_string(hide_password=False)
    asyncio.run(_server(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
    asyncio.run(_server(f'CREATE DATABASE "{SCRATCH}"'))
    config = alembic_config(Settings(env="test", database_url=url, _env_file=None))
    try:
        command.upgrade(config, BEFORE)

        async def seed() -> None:
            db = await _server(database=SCRATCH)
            user = (
                "INSERT INTO users (id, username, email, display_name, password_hash, role, is_active) "
                "VALUES (gen_random_uuid(), $1, $2, $1, 'h', $3::user_role, true) RETURNING id"
            )
            await db.fetchval(user, "grace", "g@x", "admin")
            ada = await db.fetchval(user, "ada", "a@x", "analyst")
            await db.fetchval(user, "mona", "m@x", "modeller")
            await db.execute(
                "INSERT INTO connections (id, name, kind, config, secrets, created_by, tool_access) "
                "VALUES (gen_random_uuid(), 'db', 'neo4j', '{}'::jsonb, '\\x00', $1, $2::jsonb)",
                ada,
                json.dumps({"read_schema": ["analyst", "admin"], "create_records": []}),
            )
            await db.close()

        asyncio.run(seed())
        command.upgrade(config, "head")

        async def read() -> tuple[list, list]:
            db = await _server(database=SCRATCH)
            flags = await db.fetch("SELECT username, is_platform_admin FROM users ORDER BY username")
            owned = await db.fetch(
                "SELECT u.username, c.tool_access FROM connections c JOIN users u ON u.id = c.owner_id"
            )
            await db.close()
            return [tuple(r) for r in flags], [(r["username"], json.loads(r["tool_access"])) for r in owned]

        flags, owned = asyncio.run(read())
    finally:
        asyncio.run(_server(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))

    assert flags == [("ada", False), ("grace", True), ("mona", False)]  # only the old admin is a platform admin
    assert owned == [("ada", {"read_schema": True, "create_records": False})]
