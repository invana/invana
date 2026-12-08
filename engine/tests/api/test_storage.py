"""Storage: a person picks one of their ``s3`` connections, and files go in and out of it as the person acting.

Runs against ``s3`` and ``postgres`` from the e2e databases; each test makes a bucket in s3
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
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.folder import Folder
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


def _principal(client: TestClient, account: Account) -> Principal:
    me = client.get("/api/auth/me", headers=_bearer(client, account)).json()
    return Principal(user_id=uuid.UUID(me["id"]), username=account.username, via="access_token")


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
def test_a_person_picks_their_own_storage_and_files_round_trip_through_its_switches(
    client: TestClient, add_user: Callable[..., Account], monkeypatch: pytest.MonkeyPatch
) -> None:
    owner_account, other_account = add_user("grace"), add_user("ada")
    owner = _bearer(client, owner_account)
    other = _bearer(client, other_account)
    files = _files(client, _principal(client, owner_account))
    theirs = _files(client, _principal(client, other_account))
    with pytest.raises(StorageNotSet):
        files(lambda f: f.check())
    body = {"name": "storage", "kind": "s3", "config": STORE | {"bucket": BUCKET, "prefix": "invana"}}
    store = client.post("/api/connections", json=body, headers=owner).json()
    graph = client.post(
        "/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner
    ).json()

    wrong = client.put("/api/storage", json={"connection_id": graph["id"]}, headers=owner)
    by_other = client.put("/api/storage", json={"connection_id": store["id"]}, headers=other)
    picked = client.put("/api/storage", json={"connection_id": store["id"]}, headers=owner).json()

    monkeypatch.setattr(s3, "PART", 5 * 1024 * 1024)  # the smallest part S3 takes, so a 6 MB file goes in parts
    big = b"x" * (6 * 1024 * 1024)
    path, airports = "loads/1/airports.csv", (b"code,city\n", b"BER,Berlin\nCDG,Paris\nMUC,Munich\n")

    async def read(f: Guarded, at: str = path) -> bytes:
        return b"".join([chunk async for chunk in f.read_file(at)])

    async def rows(f: Guarded) -> list[list[dict[str, Any]]]:
        return [batch async for batch in f.iter_rows(path, batch=2)]

    client.patch(f"/api/connections/{store['id']}/tools", json={"access": {"create_files": False}}, headers=owner)
    with pytest.raises(PermissionDenied):  # the owner switched writing off
        files(lambda f: f.create_file("loads/0/x.csv", _chunks(b"a\n")))
    client.patch(f"/api/connections/{store['id']}/tools", json={"access": {"create_files": True}}, headers=owner)
    created = files(lambda f: f.create_file(path, _chunks(*airports)))
    with pytest.raises(Conflict):
        files(lambda f: f.create_file(path, _chunks(b"again")))
    read_back = files(read)
    batches = files(rows)
    files(lambda f: f.create_file("loads/1/big.bin", _chunks(big)))
    big_back = files(lambda f: read(f, "loads/1/big.bin"))
    files(lambda f: f.replace_file(path, _chunks(b"code\nAAL\n")))
    replaced = files(read)
    files(lambda f: f.delete_file(path))
    with pytest.raises(StorageNotSet):  # another person's storage is theirs alone
        theirs(lambda f: f.check())

    found = client.get("/api/access/tool-calls", params={"limit": 200}, headers=owner).json()["calls"]
    calls = {(c["tool"], c["outcome"]) for c in found}

    assert wrong.status_code == 422 and by_other.status_code == 404
    assert picked["connection"] == {"id": store["id"], "name": "storage"}
    assert client.get("/api/storage", headers=other).json()["connection"] is None
    assert created.size == len(b"".join(airports)) and read_back == b"".join(airports)
    assert [len(b) for b in batches] == [2, 1] and batches[0][0] == {"code": "BER", "city": "Berlin"}
    assert big_back == big and replaced == b"code\nAAL\n"
    assert {("create_files", "ok"), ("create_files", "refused"), ("read_rows", "ok")} <= calls
    assert {("update_files", "ok"), ("delete_files", "ok")} <= calls


def test_each_person_starts_with_default_storage_and_a_choice_of_none_is_kept(
    client: TestClient, add_user: Callable[..., Account], settings: Settings
) -> None:
    account = add_user("grace")
    owner = _bearer(client, account)
    user_id = uuid.UUID(client.get("/api/auth/me", headers=owner).json()["id"])
    state = client.app.state  # type: ignore[attr-defined]
    bundled = settings.model_copy(
        update={
            "storage_url": STORE["endpoint_url"],
            "storage_access_key": STORE["access_key_id"],
            "storage_secret_key": SecretStr(STORE["secret_access_key"]),
        }
    )

    def start() -> tuple[str, str] | None:
        async def go() -> tuple[str, str] | None:
            async with state.database.session() as session:
                made = await ensure_default_storage(session, state.secret_box, bundled, user_id)
            return (made.name, made.config["prefix"]) if made else None

        return client.portal.call(go)  # type: ignore[union-attr]

    first, again = start(), start()
    picked = client.get("/api/storage", headers=owner).json()
    client.put("/api/storage", json={"connection_id": None}, headers=owner)
    after_none = start()
    kept = client.get("/api/storage", headers=owner).json()

    assert (first, again, after_none) == (("invana-storage", f"users/{user_id}"), None, None)
    assert picked["connection"]["name"] == "invana-storage" and kept["connection"] is None


@pytest.mark.usefixtures("bucket")
def test_a_connection_that_keeps_files_gets_its_own_folder_in_its_owners_storage_and_follows_a_new_pick(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    state = client.app.state  # type: ignore[attr-defined]
    graph = client.post(
        "/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner
    ).json()

    def write(name: str) -> str | None:
        """Write ``name`` through the connection's folder, as the pool gives it to a kind that keeps files; the
        refusal's code when it cannot."""

        async def go() -> str | None:
            async with state.database.session() as session:
                connection = await session.get(Connection, uuid.UUID(graph["id"]))
            folder = Folder(state.connector_pool, connection)
            try:
                store = await folder.files()
                await store.create_file(name, _chunks(b"kept\n"))
            except StorageNotSet as error:
                return error.code
            finally:
                await folder.close()
            return None

        return client.portal.call(go)  # type: ignore[union-attr]

    def keys() -> set[str]:
        s3_client = boto3.client(
            "s3",
            endpoint_url=STORE["endpoint_url"],
            aws_access_key_id=STORE["access_key_id"],
            aws_secret_access_key=STORE["secret_access_key"],
            region_name="us-east-1",
        )
        return {o["Key"] for o in s3_client.list_objects_v2(Bucket=BUCKET).get("Contents", [])}

    unset = write("before.txt")
    for name, prefix in (("first", "a"), ("second", "b")):
        body = {"name": name, "kind": "s3", "config": STORE | {"bucket": BUCKET, "prefix": prefix}}
        made = client.post("/api/connections", json=body, headers=owner).json()
        client.put("/api/storage", json={"connection_id": made["id"]}, headers=owner)
        write(f"{name}.txt")

    assert unset == "storage.not_set"  # nowhere to keep it until the owner picks storage
    assert keys() == {f"a/connectors/{graph['id']}/first.txt", f"b/connectors/{graph['id']}/second.txt"}
