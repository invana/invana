"""Fixtures shared by every test: a real Postgres database and the app on it.

The suite drops and creates ``invana_test`` on the server ``INVANA_DATABASE_URL``
points at (the compose Postgres by default), so it never touches dev data.
"""

import asyncio
import os
from collections.abc import Iterator

import asyncpg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, make_url

from invana.api.app import create_app
from invana.backend.core.config import DEV_DATABASE_URL, Settings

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


@pytest.fixture(scope="session")
def database_url() -> str:
    """A fresh, empty ``invana_test`` database, created once per run."""
    server = make_url(os.environ.get("INVANA_DATABASE_URL", DEV_DATABASE_URL))
    asyncio.run(_recreate(server))
    return server.set(database=TEST_DATABASE).render_as_string(hide_password=False)


@pytest.fixture
def settings(database_url: str) -> Settings:
    """Settings for the test database, ignoring any ``.env`` file."""
    return Settings(env="test", database_url=database_url, _env_file=None)


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """A client for the app, with its lifespan running."""
    with TestClient(app) as client:
        yield client
