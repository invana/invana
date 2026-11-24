"""SQL connections read as datasets: what they hold, their rows, and how each dataset is used.

Runs against ``postgres-test`` from the compose ``test`` profile (PostgreSQL with TimescaleDB); each test loads a
table, a view and a hypertable there and drops them afterwards.
"""

import asyncio
import os
from collections.abc import Callable, Iterator

import asyncpg
import pytest
from fastapi.testclient import TestClient

from invana.backend.access.roles import Role
from invana.backend.connectors.registry import connector_registry
from tests.api.test_connections import _bearer
from tests.conftest import Account

DATABASE = {
    "host": os.environ.get("INVANA_TEST_POSTGRES_HOST", "localhost"),
    "port": int(os.environ.get("INVANA_TEST_POSTGRES_PORT", "5433")),
    "database": "datasets",
    "password": "testpassword",
    "ssl": "disable",
}

LOAD = """
DROP TABLE IF EXISTS public.flights, public.readings CASCADE;
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE TABLE public.flights (id integer PRIMARY KEY, code text, departs timestamptz, fare numeric(8, 2));
INSERT INTO public.flights VALUES
    (1, 'BA1', '2026-11-01T09:00:00Z', 420.50), (2, 'AA100', '2026-11-02T10:30:00Z', 380.00);
CREATE VIEW public.dear_flights AS SELECT code, fare FROM public.flights WHERE fare > 400;
CREATE TABLE public.readings (time timestamptz NOT NULL, sensor text, value double precision);
SELECT create_hypertable('public.readings', 'time');
INSERT INTO public.readings VALUES ('2026-11-01T00:00:00Z', 'a', 1.5), ('2026-11-01T01:00:00Z', 'a', 2.5);
ANALYZE public.flights;
ANALYZE public.readings;
"""


def _run(sql: str) -> None:
    async def run() -> None:
        connection = await asyncpg.connect(
            host=DATABASE["host"], port=DATABASE["port"], user="postgres", password="testpassword", database="datasets"
        )
        try:
            await connection.execute(sql)
        finally:
            await connection.close()

    asyncio.run(run())


@pytest.fixture
def flights() -> Iterator[None]:
    _run(LOAD)
    yield
    _run("DROP TABLE IF EXISTS public.flights, public.readings CASCADE;")


def _connect(client: TestClient, admin: dict[str, str], kind: str) -> str:
    body = {"name": f"flights-{kind}", "kind": kind, "config": DATABASE}
    return f"/api/connections/{client.post('/api/connections', json=body, headers=admin).json()['id']}"


@pytest.mark.usefixtures("flights")
@pytest.mark.parametrize("kind", ["postgres", "timescaledb"])
def test_each_sql_kind_lists_its_datasets_with_fields_and_reads_their_rows(
    kind: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    url = _connect(client, admin, kind)

    listed = {d["name"]: d for d in client.get(f"{url}/datasets", headers=analyst).json()}
    read = client.get(f"{url}/rows", params={"dataset": "public.flights", "limit": 1}, headers=analyst).json()

    assert listed["public.flights"]["kind"] == "table" and listed["public.flights"]["count"] == 2
    assert [(f["name"], f["type"]) for f in listed["public.flights"]["fields"]] == [
        ("id", "integer"),
        ("code", "text"),
        ("departs", "timestamp with time zone"),
        ("fare", "numeric(8,2)"),
    ]
    assert listed["public.dear_flights"]["kind"] == "view"
    assert listed["public.readings"]["kind"] == ("hypertable" if kind == "timescaledb" else "table")
    if kind == "timescaledb":
        assert listed["public.readings"]["count"] == 2
        assert not any(name.startswith(("_timescaledb", "timescaledb_")) for name in listed)
    assert read == {
        "dataset": "public.flights",
        "rows": [{"id": 1, "code": "BA1", "departs": "2026-11-01T09:00:00+00:00", "fare": "420.50"}],
    }


@pytest.mark.usefixtures("flights")
def test_an_unknown_dataset_is_refused_and_a_name_cannot_inject(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    url = _connect(client, admin, "postgres")

    unknown = client.get(f"{url}/rows", params={"dataset": "public.nothing"}, headers=admin)
    injected = client.get(
        f"{url}/rows", params={"dataset": 'public.flights"; DROP TABLE public.flights; --'}, headers=admin
    )
    after = client.get(f"{url}/rows", params={"dataset": "public.flights"}, headers=admin)
    not_sql = client.get("/api/connections/nope/datasets", headers=admin)

    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")
    assert injected.status_code == 404
    assert len(after.json()["rows"]) == 2
    assert not_sql.status_code == 422


@pytest.mark.usefixtures("flights")
def test_stats_count_the_datasets_and_usage_counts_each_dataset_read(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    url = _connect(client, admin, "timescaledb")

    stats = {f["key"]: f["value"] for f in client.get(f"{url}/stats", headers=admin).json()["figures"]}
    for dataset in ("public.flights", "public.flights", "public.readings"):
        client.get(f"{url}/rows", params={"dataset": dataset}, headers=admin)
    client.get(f"{url}/datasets", headers=admin)
    usage = client.get(f"{url}/usage", headers=admin).json()
    board = client.get(f"{url}/board", params={"tab": "usage"}, headers=admin).json()

    assert stats["datasets"] == 3 and stats["size_bytes"] > 0
    assert "loaded" not in stats  # nothing produces it before Loads
    assert usage["by_dataset"] == [{"name": "public.flights", "calls": 2}, {"name": "public.readings", "calls": 1}]
    assert {r["name"]: r["calls"] for r in usage["by_tool"]} == {"read_rows": 3, "list_datasets": 1}
    assert board["rows"][2]["panels"][0]["title"] == "By dataset"


def test_a_table_streams_every_row_a_batch_at_a_time_past_the_first_thousand() -> None:
    _run(
        "DROP TABLE IF EXISTS public.many; CREATE TABLE public.many AS SELECT n AS id FROM generate_series(1, 2500) n;"
    )

    async def stream() -> list[list[dict]]:
        connector = connector_registry.get("postgres").connector().from_values(DATABASE)
        try:
            return [batch async for batch in connector.iter_rows("public.many")]
        finally:
            await connector.close()

    try:
        batches = asyncio.run(stream())
    finally:
        _run("DROP TABLE IF EXISTS public.many;")

    assert [len(b) for b in batches] == [1000, 1000, 500]
    assert batches[0][0] == {"id": 1} and batches[-1][-1] == {"id": 2500}
