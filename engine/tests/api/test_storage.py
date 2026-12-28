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
from sqlalchemy import update

from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessContext
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.folder import Folder
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.sources.datasets.builtin.s3 import connector as s3
from invana.backend.connectors.storage import StorageNotSet, claim_install_storage, ensure_default_storage, storage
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


@pytest.fixture
def install(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """The app's settings, with the tests' store as the install's own."""
    settings: Settings = client.app.state.settings  # type: ignore[attr-defined]
    monkeypatch.setattr(settings, "storage_url", STORE["endpoint_url"])
    monkeypatch.setattr(settings, "storage_bucket", BUCKET)
    monkeypatch.setattr(settings, "storage_access_key", STORE["access_key_id"])
    monkeypatch.setattr(settings, "storage_secret_key", SecretStr(STORE["secret_access_key"]))
    return settings


def _start(client: TestClient, user_id: uuid.UUID) -> str | None:
    """Give the user their default storage, as a sign-in does; its id when one was made."""
    state = client.app.state  # type: ignore[attr-defined]

    async def go() -> str | None:
        async with state.database.session() as session:
            made = await ensure_default_storage(session, state.secret_box, user_id)
        return str(made.id) if made else None

    return client.portal.call(go)  # type: ignore[union-attr]


def test_each_person_starts_with_default_storage_and_a_choice_of_none_is_kept(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    account = add_user("grace")
    owner = _bearer(client, account)
    user_id = _principal(client, account).user_id

    first, again = _start(client, user_id), _start(client, user_id)
    picked = client.get("/api/storage", headers=owner).json()
    client.put("/api/storage", json={"connection_id": None}, headers=owner)
    after_none = _start(client, user_id)
    kept = client.get("/api/storage", headers=owner).json()

    assert first is not None and (again, after_none) == (None, None)
    assert picked["connection"] == {"id": first, "name": "invana-storage"} and kept["connection"] is None


@pytest.mark.usefixtures("bucket", "install")
def test_default_storage_reaches_only_its_owners_files_and_cannot_be_aimed_elsewhere(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    ada, grace = add_user("ada"), add_user("grace")
    headers = _bearer(client, ada)
    mine = _start(client, _principal(client, ada).user_id)
    _start(client, _principal(client, grace).user_id)
    _files(client, _principal(client, grace))(lambda f: f.create_file("loads/1/pay.csv", _chunks(b"name\nGrace\n")))
    _files(client, _principal(client, ada))(lambda f: f.create_file("loads/2/mine.csv", _chunks(b"name\nAda\n")))
    url = f"/api/connections/{mine}"

    aimed = [
        client.patch(url, json={"config": config}, headers=headers)
        for config in ({"prefix": ""}, {"prefix": None}, {"bucket": "another"}, {"endpoint_url": "http://elsewhere"})
    ]
    renamed = client.patch(url, json={"name": "files"}, headers=headers)
    listed = client.get(f"{url}/datasets", headers=headers).json()
    theirs = client.get(f"{url}/rows", params={"dataset": "loads/1/pay.csv"}, headers=headers)

    assert [r.status_code for r in aimed] == [422] * 4
    assert "this install provides" in aimed[0].json()["detail"]
    assert renamed.status_code == 200 and renamed.json()["name"] == "files"
    assert renamed.json()["install_storage"] and renamed.json()["config"] == {}  # neither address nor key ID is told
    assert [d["name"] for d in listed] == ["loads/2/mine.csv"] and theirs.status_code == 404


@pytest.mark.usefixtures("bucket")
def test_the_next_start_takes_back_default_storage_made_before_and_leaves_a_persons_own(
    client: TestClient, add_user: Callable[..., Account], install: Settings
) -> None:
    ada, grace = add_user("ada"), add_user("grace")
    state = client.app.state  # type: ignore[attr-defined]
    held = STORE | {"bucket": BUCKET}

    def make(account: Account, name: str, config: dict[str, Any]) -> str:
        body = {"name": name, "kind": "s3", "config": held | config}
        return client.post("/api/connections", json=body, headers=_bearer(client, account)).json()["id"]

    cleared = make(ada, "invana-storage", {"prefix": ""})
    moved = make(grace, "renamed", {"bucket": "another", "endpoint_url": "http://elsewhere", "access_key_id": "x"})
    second = make(grace, "whole-bucket", {"prefix": ""})
    own = make(ada, "own", {"secret_access_key": "their-own", "bucket": "flights"})

    async def as_before() -> None:
        async with state.database.session() as session:
            await session.execute(update(Connection).values(install_storage=None))

    async def claim() -> int:
        async with state.database.session() as session:
            return await claim_install_storage(session, state.secret_box, install)

    client.portal.call(as_before)  # type: ignore[union-attr]
    unopened = client.get(f"/api/connections/{cleared}/datasets", headers=_bearer(client, ada))
    unedited = client.patch(
        f"/api/connections/{cleared}", json={"config": {"prefix": "y"}}, headers=_bearer(client, ada)
    )
    claimed, again = client.portal.call(claim), client.portal.call(claim)  # type: ignore[union-attr]
    found = {
        c["id"]: (c["install_storage"], c["has_secrets"], c["config"].get("bucket"))
        for account in (ada, grace)
        for c in client.get("/api/connections", headers=_bearer(client, account)).json()
    }

    assert unopened.status_code == unedited.status_code == 409  # closed until the engine has looked at it
    assert (claimed, again) == (3, 0)
    assert found == {
        cleared: (True, False, None),
        moved: (True, False, None),
        second: (True, False, None),
        own: (False, True, "flights"),
    }


@pytest.mark.usefixtures("bucket")
def test_default_storage_follows_the_installs_key(
    client: TestClient, add_user: Callable[..., Account], install: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = add_user("grace")
    principal = _principal(client, account)
    mine = uuid.UUID(_start(client, principal.user_id) or "")
    files = _files(client, principal)
    pool = client.app.state.connector_pool  # type: ignore[attr-defined]

    monkeypatch.setattr(install, "storage_secret_key", SecretStr("an-old-key"))
    before = files(lambda f: f.check())
    client.portal.call(pool.drop, mine)  # type: ignore[union-attr]  # a restart opens everything anew
    monkeypatch.setattr(install, "storage_secret_key", SecretStr(STORE["secret_access_key"]))
    after = files(lambda f: f.check())

    assert (before.ok, after.ok) == (False, True)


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
