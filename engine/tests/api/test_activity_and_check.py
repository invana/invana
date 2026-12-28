"""Activity and Check access: the Dashboard and Events read the step log, a person reads only their own steps, what was
sent needs a fresh sign-in, and Check access names the side that limits each tool.

Runs on the test Postgres and the e2e ``ollama``; no graph database is touched.
"""

import asyncio
import io
import json
import os
import uuid
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from invana.backend.ai.sessions import Session
from invana.backend.connectors.connections import Connection
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.core.secrets import SecretBox
from invana.backend.policies import activity
from invana.backend.policies.evidence import verify
from invana.backend.policies.gateway import Gateway
from invana.backend.policies.models import Level, RunStep, StepFieldDaily, StepKind, StepState
from tests.api.test_connections import _bearer
from tests.api.test_model_health import _airroutes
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
    idle = client.post("/api/agents", json={"name": "Idle"}, headers=me).json()["id"]

    dash = client.get("/api/activity/summary", headers=me).json()
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()  # a half-hour zone: its hours are not UTC's
    local = {"since": today, "until": today, "tz": "Asia/Calcutta"}  # the alias browsers send; Postgres lacks it
    day = client.get("/api/activity/summary", params=local, headers=me).json()
    unknown = client.get("/api/activity/summary", params={"tz": "Mars/Olympus"}, headers=me)
    todays = client.get("/api/activity/events", params={"kind": "llm", **local}, headers=me).json()
    page = client.get("/api/activity/events", params={"kind": "llm", "state": "sent"}, headers=me).json()
    theirs = client.get("/api/activity/events", headers=ada).json()
    one = client.get(f"/api/activity/events/{page['events'][0]['id']}", headers=me)
    stale = client.get(f"/api/activity/events/{page['events'][0]['id']}", headers={"Authorization": f"Bearer {key}"})
    not_theirs = client.get(f"/api/activity/events/{page['events'][0]['id']}", headers=ada)
    csv = client.get("/api/activity/events/export", params={"kind": "llm"}, headers=me)

    assert {k: dash["totals"][k] for k in ("steps", "refused", "sent_to_cloud")} == {
        "steps": 2,
        "refused": 0,
        "sent_to_cloud": 0,
    }
    assert sum(h["private"] for h in dash["by_hour"]) == 2
    assert len(day["by_hour"]) == 24  # every hour of the person's day, an empty one as zero
    assert day["by_hour"][0]["hour"].endswith("T00:00:00+05:30")
    assert (sum(h["private"] for h in day["by_hour"]), todays["total"]) == (2, 2)
    assert (unknown.status_code, unknown.json()["code"]) == (422, "validation_failed")
    assert [a for a in dash["agents"] if a["agent_id"] == idle] == [
        {
            "agent_id": idle,
            "agent": "Idle",
            "runs": 0,
            "to_cloud": 0,
            "wrote": 0,
            "steps": 0,
            "refused": 0,
            "sees_nothing": True,
        }
    ]
    assert (page["total"], page["events"][0]["rows"]) == (2, None)
    assert csv.text.splitlines()[0].startswith("created_at,run_id,turn_n,agent,kind,name")
    assert len(csv.text.splitlines()) == 3
    assert "Say hi." not in csv.text
    assert theirs["total"] == 0
    assert "Say hi." in one.json()["sent"]
    assert (stale.status_code, stale.json()["code"]) == (401, "auth.reauth_required")
    assert not_theirs.status_code == 404


def test_events_filtered_by_agent_and_refused_counts_those_steps_and_their_runs(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    mine = client.post("/api/agents", json={"name": "Summariser"}, headers=me).json()["id"]
    other = client.post("/api/agents", json={"name": "Booker"}, headers=me).json()["id"]
    user = client.get("/api/auth/me", headers=me).json()["id"]

    async def steps() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                runs = [Session(user_id=user, llm=LLM, title="") for _ in range(7)]
                session.add_all(runs)
                await session.flush()

                def step(agent: str, n: int, state: StepState) -> RunStep:
                    refusal = "access.field" if state is StepState.REFUSED else None
                    return RunStep(
                        user_id=user,
                        agent_id=agent,
                        session_id=runs[n].id,
                        kind=StepKind.LLM,
                        name=LLM,
                        state=state,
                        refusal=refusal,
                    )

                session.add_all([step(mine, n % 6, StepState.REFUSED) for n in range(31)])
                session.add_all([step(mine, 6, StepState.SENT), step(other, 6, StepState.REFUSED)])
        finally:
            await database.dispose()

    asyncio.run(steps())
    params = {"agent": mine, "state": "refused", "limit": 200}
    page = client.get("/api/activity/events", params=params, headers=me).json()

    assert (page["total"], page["runs"], len(page["events"])) == (31, 6, 31)
    assert {(e["agent_id"], e["state"]) for e in page["events"]} == {(mine, "refused")}


def test_a_querys_row_says_when_what_it_is_the_field_it_carried_and_that_it_was_allowed(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    user = uuid.UUID(client.get("/api/auth/me", headers=me).json()["id"])

    async def query() -> None:
        database = Database(settings)
        key = settings.encryption_key
        try:
            gate = Gateway(database, SecretBox(key), key, user_id=user, agent_id=None, graph=None)
            step = await gate.open(StepKind.QUERY, None, "find_records", sent="Law.Case")
            await gate.settle(step, StepState.SENT, rows=2, values={"Law.Case.title": Level.READABLE})
        finally:
            await database.dispose()

    asyncio.run(query())
    row = client.get("/api/activity/events", headers=me).json()["events"][0]

    assert (row["kind"], row["state"], row["carried"], row["rows"]) == ("query", "sent", ["Law.Case.title"], 2)
    assert row["created_at"]


def test_check_access_names_the_side_that_limits_a_tool(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    body = {"name": "alerts", "kind": "webhook", "config": {"url": "https://example.com/hook"}}
    hook = client.post("/api/connections", json=body, headers=admin).json()["id"]

    async def allow_tool() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                (await session.get(Connection, hook)).tool_access = {"send": True}
        finally:
            await database.dispose()

    asyncio.run(allow_tool())
    agent = client.post("/api/agents", json={"name": "Pager"}, headers=admin).json()["id"]
    tools = {"name": "Pager job", "tools": [{"connection_id": hook, "tool": "send", "mode": "allow"}]}
    policy = client.post("/api/policies", json=tools, headers=admin).json()["id"]
    client.post(f"/api/policies/{policy}/attachments", json={"agent_id": agent}, headers=admin)
    params = {"agent": agent, "destination": hook}

    uncapped = client.get("/api/policies/check", params=params, headers=admin).json()
    client.post(f"/api/policies/{policy}/attachments", json={"connection_id": hook}, headers=admin)
    capped = client.get("/api/policies/check", params=params, headers=admin).json()

    assert (uncapped["job"], uncapped["cap"], uncapped["can_run"]) == ("Pager job", None, False)
    assert [(t["tool"], t["gets"], t["limited_by"]) for t in uncapped["tools"]] == [("send", "deny", "cap")]
    assert capped["can_run"] is True
    assert [(t["tool"], t["gets"], t["limited_by"]) for t in capped["tools"]] == [("send", "allow", None)]


def test_an_evidence_pack_verifies_and_a_changed_file_fails_its_hash(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    client.post("/api/policies", json={"name": "Lab cap"}, headers=admin)

    pack = client.post("/api/activity/evidence", json={"tz": "Asia/Calcutta"}, headers=admin)
    unknown = client.post("/api/activity/evidence", json={"tz": "Mars/Olympus"}, headers=admin)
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
        assert json.loads(z.read("manifest.json"))["tz"] == "Asia/Calcutta"  # whose days the pack counts
    assert unknown.status_code == 422
    assert verify(pack.content, key)
    assert not verify(tampered.getvalue(), key)


def test_an_evidence_pack_holds_no_value_from_which_records_or_from_what_was_sent(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    _airroutes(client, settings, me, "grace")
    body = {"name": "ollama", "kind": "ollama", "config": {"url": OLLAMA}}
    connection = client.post("/api/connections", json=body, headers=me).json()["id"]
    client.patch(f"/api/connections/{connection}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=me)
    ask = {"llm": LLM, "messages": [{"role": "user", "text": "Where is QZX-7731?"}], "max_tokens": 8}
    client.post(f"/api/connections/{connection}/generate", json=ask, headers=me)
    where = [
        {"property": "code", "op": "eq", "value": "QZX-7731"},  # one value
        {"property": "city", "op": "in", "value": ["Qzxford", "Qzxminster"]},  # several
        {"property": "elev", "op": "lt", "value": 918273645},  # a number
    ]
    some = {
        "name": "Some airports",
        "models": [{"graph": "airways", "model": "AirRoutes", "default_level": "readable"}],
        "records": [{"graph": "airways", "type": "AirRoutes.airport", "where": where}],
    }
    made = client.post("/api/policies", json=some, headers=me)
    assert made.status_code == 201, made.text
    step = client.get("/api/activity/events", params={"kind": "llm"}, headers=me).json()["events"][0]["id"]
    assert "QZX-7731" in client.get(f"/api/activity/events/{step}", headers=me).json()["sent"]

    pack = client.post("/api/activity/evidence", json={}, headers=me)

    with zipfile.ZipFile(io.BytesIO(pack.content)) as z:
        files = {name: z.read(name).decode() for name in z.namelist()}
    values = ("QZX-7731", "Qzxford", "Qzxminster", "918273645")
    assert [(name, v) for name, text in files.items() for v in values if v in text] == []
    # the policy is still there, with what its Which records filter on
    policy = next(p for p in json.loads(files["policies.json"]) if p["name"] == "Some airports")
    assert [(r["type"], [(f["property"], f["op"]) for f in r["where"]]) for r in policy["records"]] == [
        ("AirRoutes.airport", [("code", "eq"), ("city", "in"), ("elev", "lt")])
    ]


def test_an_export_over_the_limit_asks_to_narrow_the_filters(
    client: TestClient, add_user: Callable[..., Account], monkeypatch: pytest.MonkeyPatch
) -> None:
    me = _bearer(client, add_user("grace"))
    body = {"name": "ollama", "kind": "ollama", "config": {"url": OLLAMA}}
    connection = client.post("/api/connections", json=body, headers=me).json()["id"]
    client.patch(f"/api/connections/{connection}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=me)
    ask = {"llm": LLM, "messages": [{"role": "user", "text": "Say hi."}], "max_tokens": 8}
    for _ in range(2):
        client.post(f"/api/connections/{connection}/generate", json=ask, headers=me)
    monkeypatch.setattr(activity, "EXPORT_MAX", 1)

    too_many = client.get("/api/activity/events/export", headers=me)
    page = client.get("/api/activity/events", headers=me).json()

    assert (too_many.status_code, too_many.json()["code"]) == (422, "activity.too_many")
    assert (page["total"], page["runs"]) == (2, 0)


def test_a_refusal_at_the_cap_marks_its_field_capped_and_a_write_says_when(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    body = {"name": "alerts", "kind": "webhook", "config": {"url": "https://example.com/hook"}}
    hook = client.post("/api/connections", json=body, headers=me).json()["id"]
    agent = client.post("/api/agents", json={"name": "Summariser"}, headers=me).json()["id"]
    user = client.get("/api/auth/me", headers=me).json()["id"]

    async def steps() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                mine = {"user_id": user, "agent_id": agent, "connection_id": hook}
                refusal = {"side": "cap", "target": "Case.Document.content"}
                session.add_all(
                    [
                        RunStep(
                            **mine,
                            kind=StepKind.LLM,
                            name="x",
                            private=False,
                            state=StepState.REFUSED,
                            refusal="access.field",
                            refusal_detail=refusal,
                        ),
                        RunStep(
                            **mine, kind=StepKind.FILE_WRITE, name="drafts/a.md", private=True, state=StepState.SENT
                        ),
                        StepFieldDaily(
                            day=datetime.now(UTC).date(),
                            agent_id=agent,
                            connection_id=hook,
                            private=True,
                            target="Case.Document.content",
                            level=Level.READABLE,
                            steps=3,
                        ),
                    ]
                )
        finally:
            await database.dispose()

    asyncio.run(steps())
    dash = client.get("/api/activity/summary", headers=me).json()

    assert [(r["destination_id"], r["target"], r["steps"]) for r in dash["refused"]] == [
        (hook, "Case.Document.content", 1)
    ]
    assert [(f["target"], f["private"], f["capped_private"], f["capped_cloud"]) for f in dash["fields"]] == [
        ("Case.Document.content", 3, False, True)
    ]
    assert [(w["path"], w["last_at"] is not None) for w in dash["writes"]] == [("drafts/a.md", True)]
    assert [(a["agent"], a["refused"], a["sees_nothing"]) for a in dash["agents"]] == [("Summariser", 1, True)]
