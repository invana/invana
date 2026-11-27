"""Fixtures shared by every test: a real Postgres database and the app on it.

The suite drops and creates ``invana_test`` on the server ``INVANA_DATABASE_URL``
points at (the compose Postgres by default), migrates it to head, and empties
every app table before each test, so it never touches dev data.
"""

import asyncio
import os
from collections.abc import Iterator
from dataclasses import dataclass

import asyncpg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, make_url

import invana.backend.models  # noqa: F401 — every table on Base.metadata
from invana.api.app import create_app
from invana.backend.access.identity.users import create_user
from invana.backend.core.config import DEV_DATABASE_URL, Settings
from invana.backend.core.db import Base, Database
from invana.backend.core.migrations import upgrade_to_head

TEST_DATABASE = "invana_test"


async def _recreate(server: URL) -> None:
    connection = await asyncpg.connect(
        host=server.host, port=server.port, user=server.username, password=server.password, database="postgres"
    )
    try:
        await connection.execute(f'DROP DATABASE IF EXISTS "{TEST_DATABASE}" WITH (FORCE)')
        await connection.execute(f'CREATE DATABASE "{TEST_DATABASE}"')
    finally:
        await connection.close()


async def _truncate(url: URL) -> None:
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    connection = await asyncpg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password, database=url.database
    )
    try:
        await connection.execute(f"TRUNCATE {tables} CASCADE")
    finally:
        await connection.close()


@pytest.fixture(scope="session")
def database_url() -> str:
    """A fresh ``invana_test`` database at the newest revision, created once per run."""
    server = make_url(os.environ.get("INVANA_DATABASE_URL", DEV_DATABASE_URL))
    asyncio.run(_recreate(server))
    url = server.set(database=TEST_DATABASE).render_as_string(hide_password=False)
    upgrade_to_head(Settings(env="test", database_url=url, _env_file=None))
    return url


@pytest.fixture(autouse=True)
def empty_tables(database_url: str) -> None:
    """Start every test with no rows in any app table."""
    asyncio.run(_truncate(make_url(database_url)))


@pytest.fixture
def settings(database_url: str) -> Settings:
    """Settings for the test database, ignoring any ``.env`` file."""
    return Settings(env="test", database_url=database_url, _env_file=None)


@dataclass(frozen=True)
class Account:
    """A user the test created, and the password they sign in with."""

    username: str
    password: str


@pytest.fixture
def add_user(settings: Settings):
    """Create a user directly in the database: ``add_user("ada")``, or a platform admin with ``admin=True``."""

    def add(username: str, admin: bool = False) -> Account:
        password = f"{username}-password-123"

        async def run() -> None:
            database = Database(settings)
            try:
                async with database.session() as session:
                    await create_user(
                        session,
                        username=username,
                        email=f"{username}@example.com",
                        password=password,
                        is_platform_admin=admin,
                    )
            finally:
                await database.dispose()

        asyncio.run(run())
        return Account(username, password)

    return add


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """A client for the app, with its lifespan running."""
    with TestClient(app) as client:
        yield client
