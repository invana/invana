"""Activity and Check access: the Dashboard and Events read the step log, a person reads only their own steps, what was
sent needs a fresh sign-in, and Check access names the side that limits each tool.

Runs on the test Postgres and the e2e ``ollama``; no graph database is touched.
"""

import asyncio
import io
import os
import zipfile
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from invana.backend.connectors.connections import Connection
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.policies.evidence import verify
from tests.api.test_connections import _bearer
from tests.conftest import Account

OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
LLM = "qwen2.5:0.5b"


@pytest.fixture(autouse=True)
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")


def test_the_dashboard_and_events_count_my_steps_only_and_what_was_sent_needs_a_fresh_sign_in(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    ada = _bearer(client, add_user("ada"))
    body = {"name": "ollama", "kind": "ollama", "config": {"url": OLLAMA}}
    connection = client.post("/api/connections", json=body, headers=me).json()["id"]
    client.patch(f"/api/connections/{connection}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=me)
    ask = {"llm": LLM, "messages": [{"role": "user", "text": "Say hi."}], "max_tokens": 8}
    for _ in range(2):
        client.post(f"/api/connections/{connection}/generate", json=ask, headers=me)
    key = client.post("/api/auth/api-keys", json={"name": "script"}, headers=me).json()["key"]

    dash = client.get("/api/activity/summary", headers=me).json()
    page = client.get("/api/activity/events", params={"kind": "llm", "state": "sent"}, headers=me).json()
    theirs = client.get("/api/activity/events", headers=ada).json()
    one = client.get(f"/api/activity/events/{page['events'][0]['id']}", headers=me)
    stale = client.get(f"/api/activity/events/{page['events'][0]['id']}", headers={"Authorization": f"Bearer {key}"})
    not_theirs = client.get(f"/api/activity/events/{page['events'][0]['id']}", headers=ada)

    assert {k: dash["totals"][k] for k in ("steps", "refused", "sent_to_cloud")} == {
        "steps": 2,
        "refused": 0,
        "sent_to_cloud": 0,
    }
    assert sum(h["private"] for h in dash["by_hour"]) == 2
    assert page["total"] == 2
    assert theirs["total"] == 0
    assert "Say hi." in one.json()["sent"]
    assert (stale.status_code, stale.json()["code"]) == (401, "auth.reauth_required")
    assert not_theirs.status_code == 404


def test_check_access_names_the_side_that_limits_a_tool(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))
    body = {"name": "alerts", "kind": "webhook", "config": {"url": "https://example.com/hook"}}
    hook = client.post("/api/connections", json=body, headers=admin).json()["id"]

    async def switch_on() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                (await session.get(Connection, hook)).tool_access = {"send": True}
        finally:
            await database.dispose()

    asyncio.run(switch_on())
    agent = client.post("/api/agents", json={"name": "Pager"}, headers=admin).json()["id"]
    tools = {"name": "Pager job", "tools": [{"connection_id": hook, "tool": "send", "on": True}]}
    policy = client.post("/api/policies", json=tools, headers=admin).json()["id"]
    client.post(f"/api/policies/{policy}/attachments", json={"agent_id": agent}, headers=admin)
    params = {"agent": agent, "destination": hook}

    uncapped = client.get("/api/policies/check", params=params, headers=admin).json()
    client.post(f"/api/policies/{policy}/attachments", json={"connection_id": hook}, headers=admin)
    capped = client.get("/api/policies/check", params=params, headers=admin).json()

    assert (uncapped["job"], uncapped["cap"], uncapped["can_run"]) == ("Pager job", None, False)
    assert [(t["tool"], t["gets"], t["limited_by"]) for t in uncapped["tools"]] == [("send", False, "cap")]
    assert capped["can_run"] is True
    assert [(t["tool"], t["gets"], t["limited_by"]) for t in capped["tools"]] == [("send", True, None)]


def test_an_evidence_pack_verifies_and_a_changed_file_fails_its_hash(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))
    client.post("/api/policies", json={"name": "Lab cap"}, headers=admin)

    pack = client.post("/api/activity/evidence", json={}, headers=admin)
    key = client.get("/api/activity/evidence/key", headers=admin).json()[0]["public_key"]
    tampered = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(pack.content)) as original, zipfile.ZipFile(tampered, "w") as copy:
        for name in original.namelist():
            data = original.read(name)
            copy.writestr(name, data.replace(b"Lab cap", b"Lab cup") if name == "policies.json" else data)

    assert pack.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(pack.content)) as z:
        assert sorted(z.namelist()) == ["activity.csv", "history.csv", "manifest.json", "manifest.sig", "policies.json"]
        assert b"Lab cap" in z.read("history.csv")
    assert verify(pack.content, key)
    assert not verify(tampered.getvalue(), key)
