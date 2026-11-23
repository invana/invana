"""S3 connections read as datasets: the files they hold, their rows, and how each file is used.

Runs against ``s3-test`` from the compose ``test`` profile (RustFS, S3-compatible); each test makes a bucket of
CSV, JSON and JSON Lines files there and deletes it afterwards.
"""

import json
import os
from collections.abc import Callable, Iterator

import boto3
import pytest
from fastapi.testclient import TestClient

from invana.backend.access.roles import Role
from tests.api.test_connections import _bearer
from tests.conftest import Account

STORE = {
    "bucket": "flight-logs",
    "prefix": "2026",
    "endpoint_url": os.environ.get("INVANA_TEST_S3_URL", "http://localhost:9002"),
    "access_key_id": "invana-test",
    "secret_access_key": "testpassword",
}

FILES = {
    "2026/flights.csv": b"id,code,fare\n1,BA1,420.50\n2,AA100,380.00\n",
    "2026/delays/nov.jsonl": b'{"code": "BA1", "minutes": 12, "cause": null}\n'
    b'{"code": "AA100", "minutes": 0, "cause": "weather"}\n',
    "2026/airports.json": json.dumps([{"iata": "LHR", "hub": True, "runways": [1, 2]}]).encode(),
    "2026/huge.json": b"[" + b'{"n": 1},' * 120_000 + b'{"n": 1}]',
    "2026/notes.txt": b"not a dataset",
    "2025/old.csv": b"id\n1\n",
}


@pytest.fixture
def bucket() -> Iterator[None]:
    s3 = boto3.client(
        "s3",
        endpoint_url=STORE["endpoint_url"],
        aws_access_key_id=STORE["access_key_id"],
        aws_secret_access_key=STORE["secret_access_key"],
        region_name="us-east-1",
    )
    s3.create_bucket(Bucket=STORE["bucket"])
    for key, body in FILES.items():
        s3.put_object(Bucket=STORE["bucket"], Key=key, Body=body)
    yield
    for key in FILES:
        s3.delete_object(Bucket=STORE["bucket"], Key=key)
    s3.delete_bucket(Bucket=STORE["bucket"])


def _connect(client: TestClient, admin: dict[str, str], name: str = "flight-logs", **config: str) -> str:
    body = {"name": name, "kind": "s3", "config": STORE | config}
    return f"/api/connections/{client.post('/api/connections', json=body, headers=admin).json()['id']}"


@pytest.mark.usefixtures("bucket")
def test_s3_lists_its_files_with_fields_and_reads_their_rows(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    url = _connect(client, admin)

    listed = {d["name"]: d for d in client.get(f"{url}/datasets", headers=analyst).json()}

    def rows(name: str) -> list[dict]:
        return client.get(f"{url}/rows", params={"dataset": name, "limit": 1}, headers=analyst).json()["rows"]

    assert set(listed) == {"flights.csv", "delays/nov.jsonl", "airports.json", "huge.json"}
    assert {d["kind"] for d in listed.values()} == {"file"} and {d["count"] for d in listed.values()} == {None}
    assert [(f["name"], f["type"]) for f in listed["delays/nov.jsonl"]["fields"]] == [
        ("code", "string"),
        ("minutes", "number"),
        ("cause", "string"),
    ]
    assert [f["type"] for f in listed["airports.json"]["fields"]] == ["string", "boolean", "array"]
    assert listed["huge.json"]["fields"] == []
    assert rows("flights.csv") == [{"id": "1", "code": "BA1", "fare": "420.50"}]
    assert rows("delays/nov.jsonl") == [{"code": "BA1", "minutes": 12, "cause": None}]
    assert rows("airports.json") == [{"iata": "LHR", "hub": True, "runways": [1, 2]}]


@pytest.mark.usefixtures("bucket")
def test_an_unknown_file_a_json_file_too_large_a_missing_bucket_and_a_stopped_store_are_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    url = _connect(client, admin)

    unknown = client.get(f"{url}/rows", params={"dataset": "notes.txt"}, headers=admin)
    huge = client.get(f"{url}/rows", params={"dataset": "huge.json"}, headers=admin)
    no_bucket = client.get(f"{_connect(client, admin, 'no-bucket', bucket='no-such-bucket')}/datasets", headers=admin)
    stopped = client.get(
        f"{_connect(client, admin, 'stopped', endpoint_url='http://localhost:1')}/datasets", headers=admin
    )

    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")
    assert (huge.status_code, huge.json()["code"]) == (502, "source_refused")
    assert (no_bucket.status_code, no_bucket.json()["code"]) == (502, "source_refused")
    assert (stopped.status_code, stopped.json()["code"]) == (502, "source_unavailable")


@pytest.mark.usefixtures("bucket")
def test_stats_count_the_files_and_usage_counts_each_file_read(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    url = _connect(client, admin)

    stats = {f["key"]: f["value"] for f in client.get(f"{url}/stats", headers=admin).json()["figures"]}
    for dataset in ("flights.csv", "flights.csv", "airports.json"):
        client.get(f"{url}/rows", params={"dataset": dataset}, headers=admin)
    usage = client.get(f"{url}/usage", headers=admin).json()

    readable = ("2026/flights.csv", "2026/delays/nov.jsonl", "2026/airports.json", "2026/huge.json")
    assert stats == {"datasets": 4, "size_bytes": sum(len(FILES[k]) for k in readable)}
    assert usage["by_dataset"] == [{"name": "flights.csv", "calls": 2}, {"name": "airports.json", "calls": 1}]
