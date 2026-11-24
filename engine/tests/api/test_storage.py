"""Storage: an admin picks an ``s3`` connection, and files go in and out of it as the person acting.

Runs against ``s3-test`` and ``postgres-test`` from the compose ``test`` profile; each test makes a bucket in s3-test
and empties and deletes it afterwards. File calls run on the app's own loop (``client.portal``), through the guard.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessContext
from invana.backend.access.roles import Role
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.sources.datasets.builtin.s3 import connector as s3
from invana.backend.connectors.storage import StorageNotSet, ensure_default_storage, storage
from invana.backend.core.config import Settings
from invana.backend.core.errors import Conflict, PermissionDenied
from tests.api.test_connections import NEO4J, _bearer
from tests.api.test_files import STORE
from tests.conftest import Account

BUCKET = "invana-storage-test"


@pytest.fixture
def bucket() -> Iterator[None]:
    client = boto3.client(
        "s3",
        endpoint_url=STORE["endpoint_url"],
        aws_access_key_id=STORE["access_key_id"],
        aws_secret_access_key=STORE["secret_access_key"],
        region_name="us-east-1",
    )
    client.create_bucket(Bucket=BUCKET)
    yield
    for item in client.list_objects_v2(Bucket=BUCKET).get("Contents", []):
        client.delete_object(Bucket=BUCKET, Key=item["Key"])
    client.delete_bucket(Bucket=BUCKET)


def _principal(client: TestClient, account: Account, role: Role) -> Principal:
    me = client.get("/api/auth/me", headers=_bearer(client, account)).json()
    return Principal(user_id=uuid.UUID(me["id"]), username=account.username, role=role, via="access_token")


async def _chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


def _files(client: TestClient, principal: Principal) -> Callable[[Callable[[Guarded], Any]], Any]:
    """Run ``act`` with the storage connection guarded for ``principal``, on the app's loop."""
    state = client.app.state  # type: ignore[attr-defined]

    def run(act: Callable[[Guarded], Any]) -> Any:
        async def go() -> Any:
            async with state.database.session() as session:
                files = await storage(session, state.connector_pool, principal)
            files.record = CallRecord(state.access_recorder, _context())
            return await act(files)

        return client.portal.call(go)  # type: ignore[union-attr]

    return run


def _context() -> AccessContext:
    return AccessContext(method="TEST", path="/test", request_id="test")


@pytest.mark.usefixtures("bucket")
def test_an_admin_picks_storage_and_files_round_trip_as_the_person_acting(
    client: TestClient, add_user: Callable[..., Account], monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_account, modeller_account, analyst_account = (
        add_user("grace", role=Role.ADMIN),
        add_user("sam", role=Role.MODELLER),
        add_user("ada"),
    )
    admin = _bearer(client, admin_account)
    files = {
        "modeller": _files(client, _principal(client, modeller_account, Role.MODELLER)),
        "analyst": _files(client, _principal(client, analyst_account, Role.ANALYST)),
    }
    with pytest.raises(StorageNotSet):
        files["modeller"](lambda f: f.check())
    body = {"name": "storage", "kind": "s3", "config": STORE | {"bucket": BUCKET, "prefix": "invana"}}
    store = client.post("/api/connections", json=body, headers=admin).json()
    graph = client.post(
        "/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=admin
    ).json()

    wrong = client.put("/api/storage", json={"connection_id": graph["id"]}, headers=admin)
    picked = client.put("/api/storage", json={"connection_id": store["id"]}, headers=admin).json()
    by_analyst = client.put("/api/storage", json={"connection_id": None}, headers=_bearer(client, analyst_account))

    monkeypatch.setattr(s3, "PART", 5 * 1024 * 1024)  # the smallest part S3 takes, so a 6 MB file goes in parts
    big = b"x" * (6 * 1024 * 1024)
    path, airports = "loads/1/airports.csv", (b"code,city\n", b"BER,Berlin\nCDG,Paris\nMUC,Munich\n")

    async def read(f: Guarded, at: str = path) -> bytes:
        return b"".join([chunk async for chunk in f.read_file(at)])

    async def rows(f: Guarded) -> list[list[dict[str, Any]]]:
        return [batch async for batch in f.iter_rows(path, batch=2)]

    created = files["modeller"](lambda f: f.create_file(path, _chunks(*airports)))
    with pytest.raises(Conflict):
        files["modeller"](lambda f: f.create_file(path, _chunks(b"again")))
    with pytest.raises(PermissionDenied):
        files["analyst"](lambda f: f.create_file("loads/2/x.csv", _chunks(b"a\n")))
    read_back = files["analyst"](read)
    batches = files["analyst"](rows)
    files["modeller"](lambda f: f.create_file("loads/1/big.bin", _chunks(big)))
    big_back = files["modeller"](lambda f: read(f, "loads/1/big.bin"))
    files["modeller"](lambda f: f.replace_file(path, _chunks(b"code\nAAL\n")))
    replaced = files["analyst"](read)
    files["modeller"](lambda f: f.delete_file(path))

    events = client.get("/api/access/events", params={"action": "tool_called"}, headers=admin).json()["events"]
    calls = {(e["tool"], e["outcome"]) for e in events}

    assert wrong.status_code == 422 and by_analyst.status_code == 403
    assert picked["connection"] == {"id": store["id"], "name": "storage"}
    assert created.size == len(b"".join(airports)) and read_back == b"".join(airports)
    assert [len(b) for b in batches] == [2, 1] and batches[0][0] == {"code": "BER", "city": "Berlin"}
    assert big_back == big and replaced == b"code\nAAL\n"
    assert {("create_files", "allowed"), ("create_files", "denied"), ("read_rows", "allowed")} <= calls
    assert {("update_files", "allowed"), ("delete_files", "allowed")} <= calls


def test_a_deployment_starts_with_default_storage_and_an_admins_choice_of_none_is_kept(
    client: TestClient, add_user: Callable[..., Account], settings: Settings
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    state = client.app.state  # type: ignore[attr-defined]
    bundled = settings.model_copy(
        update={
            "storage_url": STORE["endpoint_url"],
            "storage_access_key": STORE["access_key_id"],
            "storage_secret_key": SecretStr(STORE["secret_access_key"]),
        }
    )

    def start() -> str | None:
        async def go() -> str | None:
            async with state.database.session() as session:
                made = await ensure_default_storage(session, state.secret_box, bundled)
            return made.name if made else None

        return client.portal.call(go)  # type: ignore[union-attr]

    first, again = start(), start()
    picked = client.get("/api/storage", headers=admin).json()
    client.put("/api/storage", json={"connection_id": None}, headers=admin)
    after_none = start()
    kept = client.get("/api/storage", headers=admin).json()

    assert (first, again, after_none) == ("invana-storage", None, None)
    assert picked["connection"]["name"] == "invana-storage" and kept["connection"] is None
