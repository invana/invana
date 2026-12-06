"""File steps: an agent lists, reads and writes the paths its job gives on a file store, through the gateway; a None
path, a path the LLM's cap holds back, and a tool call after a read its server's cap does not give are refused; the
person undoes a write from Activity.

Runs against ``s3`` from the e2e databases (RustFS), the MCP server the test starts and the test Postgres; no graph
database. The LLM is only where a read goes: nothing is sent to it.
"""

import json
import os
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai import mcp_tools
from invana.backend.ai.tools import files, registry
from invana.backend.connectors.connections import Connection
from invana.backend.core.errors import InvanaError
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.compiled import matches
from invana.backend.policies.gateway import Gateway
from tests.api.sign_in import sign_in
from tests.api.test_connections import _bearer
from tests.conftest import Account
from tests.mcp_server import start_mcp_server

STORE = {
    "bucket": "case-files",
    "prefix": "firm",
    "endpoint_url": os.environ.get("INVANA_TEST_S3_URL", "http://localhost:9002"),
    "access_key_id": "invana-test",
    "secret_access_key": "testpassword",
}
FILES = {
    "firm/cases/brief.md": b"# Brief\nHearing on Monday.\n",
    "firm/cases/scan.pdf": b"%PDF-1.7\x00\x01\x02",
    "firm/cases/sealed/order.md": b"Sealed order.\n",
}
OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")


@pytest.fixture
def bucket() -> Iterator[Any]:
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
    yield s3
    for found in s3.list_objects_v2(Bucket=STORE["bucket"]).get("Contents", []):
        s3.delete_object(Bucket=STORE["bucket"], Key=found["Key"])
    s3.delete_bucket(Bucket=STORE["bucket"])


@pytest.fixture
def flights(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    server = start_mcp_server()
    yield server.url
    server.stop()


def _setup(client: TestClient, owner: dict[str, str], cap_paths: list[dict[str, str]]) -> dict[str, str]:
    """A store, an LLM provider capped at ``cap_paths``, and an agent whose job reads and writes ``cases/*`` but never
    ``cases/sealed/*``."""
    store = client.post(
        "/api/connections", json={"name": "cases", "kind": "s3", "config": STORE}, headers=owner
    ).json()["id"]
    llm = client.post(
        "/api/connections", json={"name": "ollama", "kind": "ollama", "config": {"url": OLLAMA}}, headers=owner
    ).json()["id"]
    agent = client.post("/api/agents", json={"name": "Clerk"}, headers=owner).json()["id"]
    paths = [
        {"connection_id": store, "path": "cases/*", "access": "read_write"},
        {"connection_id": store, "path": "cases/sealed/*", "access": "none"},
    ]
    job = client.post("/api/policies", json={"name": "Clerk job", "paths": paths}, headers=owner).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": agent}, headers=owner)
    cap_body = {"name": "Ollama cap", "paths": [{"connection_id": store} | p for p in cap_paths]}
    cap = client.post("/api/policies", json=cap_body, headers=owner).json()["id"]
    client.post(f"/api/policies/{cap}/attachments", json={"connection_id": llm}, headers=owner)
    return {"store": store, "llm": llm, "agent": agent}


def _run(client: TestClient, ids: dict[str, str], act: Callable[..., Any]) -> Any:
    """``act(gate, principal, llm, reach, offers)`` as the agent, on a fresh gateway."""
    state = client.app.state  # type: ignore[attr-defined]

    async def go() -> Any:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            llm = await session.get(Connection, uuid.UUID(ids["llm"]))
        principal = Principal(user.id, user.username, "access_token")
        key = state.settings.encryption_key
        gate = Gateway(
            state.database, SecretBox(key), key, user_id=user.id, agent_id=uuid.UUID(ids["agent"]), graph=None
        )
        await gate.begin()
        reach = await gate.reach(llm)
        pool = state.connector_pool
        run = registry.ToolRun(
            state.database,
            pool,
            principal,
            state.settings,
            None,
            reach=reach,
            gate=gate,
            destination=llm,
            stores=await files.stores(pool, principal, None, reach),
            skills=frozenset({files.FILES.name}),
        )
        offers = {n: (run, n) for n in registry.offered(run) if registry.REGISTRY[n].skill is files.FILES}
        return await act(gate, principal, llm, reach, offers)

    return client.portal.call(go)


def _call(client: TestClient) -> Callable[..., Any]:

    async def call(gate: Gateway, principal: Principal, llm: Connection, reach: Any, offer: Any, **args: Any) -> Any:
        run, name = offer  # an offered file tool, and the run it is offered in
        try:
            return (await registry.call(run, name, {"store": "cases", **args})).text
        except InvanaError as error:
            return error

    return call


def test_an_agent_reads_and_writes_the_paths_its_job_gives_and_the_person_undoes_the_write(
    bucket: Any, client: TestClient, add_user: Callable[..., Account], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    owner = _bearer(client, add_user("grace"))
    ids = _setup(client, owner, [{"path": "cases/*", "access": "read"}])
    call = _call(client)

    async def act(gate: Gateway, principal: Principal, llm: Connection, reach: Any, offers: Any) -> Any:
        return (
            sorted(offers),
            await call(gate, principal, llm, reach, offers["list_files"], prefix="cases/"),
            await call(gate, principal, llm, reach, offers["read_file"], path="cases/brief.md"),
            await call(gate, principal, llm, reach, offers["read_file"], path="cases/sealed/order.md"),
            await call(gate, principal, llm, reach, offers["read_file"], path="cases/scan.pdf"),
            await call(
                gate, principal, llm, reach, offers["write_file"], path="cases/brief.md", text="Moved.", replace=True
            ),
        )

    names, listed, read, sealed, scan, wrote = _run(client, ids, act)
    write = client.get("/api/activity/events", params={"kind": "file_write"}, headers=owner).json()["events"][0]
    before = client.get(f"/api/activity/events/{write['id']}", headers=owner).json()["undo"]
    undone = client.post(f"/api/activity/events/{write['id']}/undo", headers=owner)
    again = client.post(f"/api/activity/events/{write['id']}/undo", headers=owner)
    after = client.get(f"/api/activity/events/{write['id']}", headers=owner).json()["undo"]
    reads = client.get("/api/activity/events", params={"kind": "file_read"}, headers=owner).json()["events"]

    assert names == ["list_files", "read_file", "write_file"]
    assert '"cases/brief.md"' in listed and "sealed" not in listed
    assert "Hearing on Monday." in read
    assert (sealed.code, sealed.extra["side"], sealed.extra["target"]) == (
        "access.path",
        "job",
        "cases/sealed/order.md",
    )
    assert scan.code == "files.not_text"
    assert '"created": false' in wrote
    assert (before, undone.status_code, again.status_code, after) == ("can", 200, 404, "done")
    assert (undone.json()["agent_id"], undone.json()["kind"]) == (None, "file_undo")
    assert (
        bucket.get_object(Bucket=STORE["bucket"], Key="firm/cases/brief.md")["Body"].read()
        == FILES["firm/cases/brief.md"]
    )
    assert sorted((s["name"], s["state"], s["refusal"]) for s in reads) == [
        ("cases/", "sent", None),
        ("cases/brief.md", "sent", None),
        ("cases/scan.pdf", "failed", None),
        ("cases/sealed/order.md", "refused", "access.path"),
    ]
    assert {s["cap"] for s in reads} == {"Ollama cap"}


def test_the_llms_cap_holds_a_path_back_and_a_tool_call_after_a_read_its_server_may_not_read_is_refused(
    bucket: Any, flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    ids = _setup(client, owner, [{"path": "cases/brief.md", "access": "read"}])
    pending = sign_in(client, owner, {"kind": "mcp-server", "url": flights})
    body = {"name": "flights", "kind": "mcp-server", "config": {"url": flights}, "oauth_pending_id": pending}
    server = client.post("/api/connections", json=body, headers=owner).json()["id"]
    client.patch(f"/api/connections/{server}/tools", json={"access": {"find_flight": True}}, headers=owner)
    job = client.get("/api/policies", headers=owner).json()
    clerk = next(p for p in job if p["name"] == "Clerk job")
    tabs = {k: clerk[k] for k in ("name", "models", "fields", "records", "paths")}
    tabs["tools"] = [{"connection_id": server, "tool": "find_flight", "mode": "allow"}]
    client.put(f"/api/policies/{clerk['id']}", json=tabs, headers=owner)
    cap = client.post("/api/policies", json={"name": "Flights cap"}, headers=owner).json()["id"]
    client.post(f"/api/policies/{cap}/attachments", json={"connection_id": server}, headers=owner)
    call = _call(client)
    pool = client.app.state.connector_pool  # type: ignore[attr-defined]

    async def act(gate: Gateway, principal: Principal, llm: Connection, reach: Any, offers: Any) -> Any:
        listed = await call(gate, principal, llm, reach, offers["list_files"], prefix="cases/")
        held = await call(gate, principal, llm, reach, offers["read_file"], path="cases/scan.pdf")
        before = await mcp_tools.call(offers["list_files"][0], *await _flight(gate, pool, principal))
        await call(gate, principal, llm, reach, offers["read_file"], path="cases/brief.md")
        try:
            await mcp_tools.call(offers["list_files"][0], *await _flight(gate, pool, principal))
        except InvanaError as error:
            return listed, held, before, error
        return listed, held, before, None

    listed, held, before, after = _run(client, ids, act)
    reads = client.get("/api/activity/events", params={"kind": "file_read"}, headers=owner).json()["events"]
    listing = sorted((s["state"], s["refusal"]) for s in reads if s["name"] == "cases/")

    assert json.loads(listed) == {"files": ["cases/brief.md"], "more": False, "held_back": 1}
    assert listing == [("refused", "access.path"), ("sent", None)]
    assert (held.code, held.extra["side"]) == ("access.path", "cap")
    assert "BA1" in before
    assert after is not None and (after.code, after.extra["side"], after.extra["target"]) == (
        "access.path",
        "cap",
        "cases/brief.md",
    )


def test_a_write_after_a_read_to_a_path_a_cap_reads_without_what_was_read_is_refused(
    bucket: Any, client: TestClient, add_user: Callable[..., Account], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    owner = _bearer(client, add_user("grace"))
    ids = _setup(client, owner, [{"path": "cases/*", "access": "read"}])
    cloud = client.post(
        "/api/connections", json={"name": "cloud", "kind": "ollama", "config": {"url": OLLAMA}}, headers=owner
    ).json()["id"]
    paths = [{"connection_id": ids["store"], "path": "cases/draft-*", "access": "read"}]
    cap = client.post("/api/policies", json={"name": "Cloud cap", "paths": paths}, headers=owner).json()["id"]
    client.post(f"/api/policies/{cap}/attachments", json={"connection_id": cloud}, headers=owner)
    call = _call(client)

    async def act(gate: Gateway, principal: Principal, llm: Connection, reach: Any, offers: Any) -> Any:
        write = offers["write_file"]
        unread = await call(gate, principal, llm, reach, write, path="cases/draft-a.md", text="A.", replace=False)
        await call(gate, principal, llm, reach, offers["read_file"], path="cases/brief.md")
        spread = await call(gate, principal, llm, reach, write, path="cases/draft-b.md", text="B.", replace=False)
        kept = await call(gate, principal, llm, reach, write, path="cases/notes.md", text="N.", replace=False)
        return unread, spread, kept

    unread, spread, kept = _run(client, ids, act)

    assert '"created": true' in unread and '"created": true' in kept
    assert (spread.code, spread.extra["side"], spread.extra["policy"], spread.extra["target"]) == (
        "access.path",
        "cap",
        "Cloud cap",
        "cases/brief.md",
    )


async def _flight(gate: Gateway, pool: Any, principal: Principal) -> tuple[Any, dict[str, str]]:
    async with gate.database.session() as session:
        server = await session.scalar(select(Connection).where(Connection.name == "flights"))
    offers = await mcp_tools.offered(pool, principal, None, await gate.reach(server))
    return offers["flights__find_flight"], {"code": "BA1"}


def test_a_store_as_a_policy_sees_it_names_each_folder_and_none_wins(
    bucket: Any, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    ids = _setup(client, owner, [])
    job = next(p for p in client.get("/api/policies", headers=owner).json() if p["name"] == "Clerk job")["id"]

    seen = client.get(f"/api/policies/{job}/stores/{ids['store']}", headers=owner).json()
    not_a_store = client.get(f"/api/policies/{job}/stores/{ids['llm']}", headers=owner).json()

    assert seen["listed"] is True and seen["more"] is False
    assert {f["folder"]: f["access"] for f in seen["folders"]} == {
        "": "none",
        "cases": "read_write",
        "cases/sealed": "none",
    }
    assert (not_a_store["listed"], not_a_store["folders"]) == (False, [])


def test_a_star_stays_in_its_folder_and_two_stars_cross_folders() -> None:
    assert matches("cases/a.md", "cases/*")
    assert not matches("cases/sealed/b.md", "cases/*")
    assert matches("cases/sealed/b.md", "cases/**")
    assert matches("cases/sheet.pdf", "cases/**/sheet.pdf")
