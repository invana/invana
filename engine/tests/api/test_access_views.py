"""The views behind the Access and Agents boards: what sees nothing, the map, what limits a policy, who gains from
a change, each LLM with its cap, and how each policy fits an agent's job.

Runs on the test Postgres and the e2e ``ollama``; the tabs used are Tools (a webhook server), a Graph whose model
is published without a connector, and runs written straight to Postgres, so no graph database is touched.
"""

import asyncio
import os
from collections.abc import Callable
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import User
from invana.backend.ai.sessions import Session
from invana.backend.connectors.connections import Connection
from invana.backend.core.config import Settings
from invana.backend.core.db import Database, utcnow
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.models import RunStep, StepKind, StepState
from tests.api.test_connections import _bearer
from tests.api.test_model_health import _airroutes
from tests.conftest import Account

OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
LLM = "qwen2.5:0.5b"


@pytest.fixture(autouse=True)
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")


def _world(client: TestClient, admin: dict[str, str]) -> dict[str, str]:
    """An LLM in use and set as the default, a webhook server, an agent whose job switches the webhook's send on."""
    llm = client.post(
        "/api/connections", json={"name": "lab", "kind": "ollama", "config": {"url": OLLAMA}}, headers=admin
    ).json()["id"]
    client.patch(f"/api/connections/{llm}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin)
    client.put("/api/llm-defaults", json={"assistant": {"connection_id": llm, "llm": LLM}}, headers=admin)
    hook = client.post(
        "/api/connections",
        json={"name": "alerts", "kind": "webhook", "config": {"url": "https://example.com/hook"}},
        headers=admin,
    ).json()["id"]
    agent = client.post("/api/agents", json={"name": "Pager", "instructions": "Send an alert."}, headers=admin).json()
    return {"llm": llm, "hook": hook, "agent": agent["id"]}


def test_what_sees_nothing_and_the_map_follow_what_is_attached(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)

    before = client.get("/api/policies/sees-nothing", headers=admin).json()
    job = client.post(
        "/api/policies",
        json={"name": "Pager job", "tools": [{"connection_id": w["hook"], "tool": "send", "mode": "allow"}]},
        headers=admin,
    ).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": w["agent"]}, headers=admin)
    after = client.get("/api/policies/sees-nothing", headers=admin).json()
    the_map = client.get("/api/policies/overview", headers=admin).json()

    assert sorted((s["kind"], s["name"]) for s in before) == [("agent", "Pager"), ("llm", "lab"), ("mcp", "alerts")]
    assert all(s["added_at"] and s["runs"] == 0 for s in before)  # nothing has run yet
    assert sorted((s["kind"], s["name"]) for s in after) == [("llm", "lab"), ("mcp", "alerts")]
    pager = next(a for a in the_map["agents"] if a["name"] == "Pager")
    sends = sorted(s["destination_id"] for s in pager["sends_to"])
    assert (pager["status"], pager["job_id"], sends) == ("ok", job, sorted([w["llm"], w["hook"]]))
    assert pager["to_cloud"] is True  # the webhook is outside the network
    assert {d["name"]: (d["kind"], d["private"], d["cap_id"]) for d in the_map["destinations"]} == {
        "lab": ("llm", True, None),
        "alerts": ("mcp", False, None),
    }
    assert next(p for p in the_map["policies"] if p["id"] == job)["used_as"] == ["job"]


def test_limits_name_each_destination_and_impact_names_who_gains_a_tool(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)
    tabs = {"name": "Pager job", "tools": [{"connection_id": w["hook"], "tool": "send", "mode": "deny"}]}
    job = client.post("/api/policies", json=tabs, headers=admin).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": w["agent"]}, headers=admin)
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": w["llm"]}, headers=admin)

    held = client.get(f"/api/policies/{job}/limits", headers=admin).json()
    capping = client.get(f"/api/policies/{starter}", headers=admin).json()["attached"]
    gains = client.post(
        f"/api/policies/{job}/impact",
        json={**tabs, "tools": [{"connection_id": w["hook"], "tool": "send", "mode": "allow"}]},
        headers=admin,
    ).json()["gains"]

    assert {(h["destination"], h["cap"]) for h in held} == {("lab", "Metadata only"), ("alerts", None)}
    assert [(a["name"], a["destination_kind"]) for a in capping if a["kind"] == "cap"] == [("lab", "llm")]
    assert next(h for h in held if h["cap"])["held"]["files"] is False
    assert [(g["agent"], g["destination"], g["tools"]) for g in gains] == [
        ("Pager", "lab", ["send"]),
        ("Pager", "alerts", ["send"]),
    ]


def test_each_llm_shows_its_cap_and_what_the_agent_would_get_there(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)
    job = client.post("/api/policies", json={"name": "Pager job"}, headers=admin).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": w["agent"]}, headers=admin)

    new_agent = client.get("/api/agents/llms", headers=admin).json()
    uncapped = client.get(f"/api/agents/{w['agent']}/llms", headers=admin).json()
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": w["llm"]}, headers=admin)
    capped = client.get(f"/api/agents/{w['agent']}/llms", headers=admin).json()

    assert [(c["llm"], c["cap"], c["gets"], c["private"]) for c in new_agent] == [(LLM, None, None, True)]
    assert [(c["cap"], c["gets"]) for c in uncapped] == [(None, "nothing")]
    assert [(c["cap"], c["gets"]) for c in capped] == [("Metadata only", "all")]


def test_a_policy_that_leaves_a_needed_tool_off_is_short_and_one_that_switches_it_on_fits(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)
    on = {"name": "Pager on", "tools": [{"connection_id": w["hook"], "tool": "send", "mode": "allow"}]}
    client.post("/api/policies", json=on, headers=admin)

    fits = client.post("/api/policies/fit", json={"agent_id": w["agent"]}, headers=admin).json()

    by_name = {f["policy"]: (f["verdict"], f["refused"]) for f in fits}
    assert by_name["Pager on"] == ("fits", [])
    assert by_name["Metadata only"] == ("short", ["alerts/send"])
    assert fits[0]["policy"] == "Pager on"


def test_drafting_by_an_llm_sends_nothing_to_one_without_a_cap(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)
    ask = {"agent_id": w["agent"]}

    uncapped = client.post("/api/policies/suggest", json=ask, headers=admin).json()
    steps_before = client.get("/api/activity/events", headers=admin).json()["total"]
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": w["llm"]}, headers=admin)
    capped = client.post("/api/policies/suggest", json=ask, headers=admin).json()
    steps = client.get("/api/activity/events", params={"kind": "llm"}, headers=admin).json()

    assert uncapped["source"] == "names"
    assert steps_before == 0  # nothing was sent to the uncapped LLM
    assert capped["source"] in ("llm", "names")  # a 0.5B LLM may answer with no JSON; then the names it spells out
    assert steps["total"] == 1
    assert all(t["mode"] == "deny" for t in capped["tools"])


def _runs(settings: Settings, username: str, agent_id: str, now_llm: str) -> None:
    """One run at an LLM the agent no longer uses, then two runs at ``now_llm``, each refused at a file."""

    async def run() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                user = await session.scalar(select(User).where(User.username == username))
                old = Connection(name="old", kind="ollama", config={}, secrets=b"", owner_id=user.id)
                store = Connection(name="care", kind="neo4j", config={}, secrets=b"", owner_id=user.id)
                session.add_all([old, store])
                await session.flush()
                graph = Graph(name="care", owner_id=user.id, connection_id=store.id)
                session.add(graph)
                await session.flush()
                start = utcnow() - timedelta(hours=2)
                runs = [(old.id, None), (now_llm, "cases/a.pdf"), (now_llm, "cases/b.pdf")]
                for n, (connection_id, refused_at) in enumerate(runs):
                    talk = Session(
                        user_id=user.id, graph_id=graph.id, connection_id=None, llm=LLM, title="Run", agent_id=agent_id
                    )
                    session.add(talk)
                    await session.flush()
                    session.add(
                        RunStep(
                            session_id=talk.id,
                            user_id=user.id,
                            agent_id=agent_id,
                            kind=StepKind.LLM,
                            connection_id=connection_id,
                            name=LLM,
                            state=StepState.REFUSED if refused_at else StepState.SENT,
                            refusal="access.path" if refused_at else None,
                            refusal_detail={"side": "cap", "target": refused_at} if refused_at else None,
                            created_at=start + timedelta(minutes=10 * n),
                        )
                    )
        finally:
            await database.dispose()

    asyncio.run(run())


def test_an_agents_story_starts_at_its_switch_and_names_its_last_refusal(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)
    spare = client.post(
        "/api/connections", json={"name": "spare", "kind": "ollama", "config": {"url": OLLAMA}}, headers=admin
    ).json()["id"]
    client.patch(f"/api/connections/{spare}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin)
    body = {"name": "Pager", "fallback_connection_id": spare, "fallback_llm": LLM}
    assert client.put(f"/api/agents/{w['agent']}", json=body, headers=admin).status_code == 200
    _runs(settings, "grace", w["agent"], w["llm"])

    pager = next(
        a for a in client.get("/api/policies/overview", headers=admin).json()["agents"] if a["name"] == "Pager"
    )

    sends = {s["destination_id"]: s["since"] for s in pager["sends_to"]}
    assert list(sends) == [w["llm"], spare]  # its own LLM (the default), then its fallback
    assert sends[w["llm"]] is not None  # the first run after the switch, not the run at the old LLM
    assert sends[spare] is None  # never sent there
    assert pager["refused_runs_since"] == 2
    refusal = pager["last_refusal"]
    assert (refusal["refusal"], refusal["side"], refusal["target"]) == ("access.path", "cap", "cases/b.pdf")
    check = client.get(
        "/api/policies/check", params={"agent": w["agent"], "destination": w["llm"]}, headers=admin
    ).json()
    assert (check["since"], check["refused_runs_since"], check["last_refusal"]) == (
        sends[w["llm"]],
        2,
        refusal,
    )  # the Check access banner tells the map's story


def test_the_graph_filter_keeps_its_policies_a_model_counts_its_fields_and_a_sealed_filter_is_refused(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)
    _airroutes(client, settings, admin, "grace")
    model = {"graph": "airways", "model": "AirRoutes", "default_level": "readable"}
    whole = client.post("/api/policies", json={"name": "Routes", "models": [model]}, headers=admin).json()["id"]
    hidden = {"graph": "airways", "target": "AirRoutes.airport.city", "level": "hidden"}
    sealed = {"graph": "airways", "target": "AirRoutes.airport.code", "level": "sealed"}
    which = {"graph": "airways", "type": "AirRoutes.airport", "where": [{"property": "code", "op": "ne", "value": "X"}]}
    refused = client.post(
        "/api/policies",
        json={"name": "Sealed", "models": [model], "fields": [sealed], "records": [which]},
        headers=admin,
    )
    clash = client.post(
        "/api/policies/sealed",
        json={"name": "Sealed", "models": [model], "fields": [sealed], "records": [which]},
        headers=admin,
    ).json()
    kept = client.post(
        "/api/policies/sealed",
        json={"name": "Hid", "models": [model], "fields": [hidden], "records": [which]},
        headers=admin,
    ).json()
    less = {"name": "Routes less", "models": [model], "fields": [hidden]}
    client.post("/api/policies", json=less, headers=admin)
    tools = {"name": "Pager job", "tools": [{"connection_id": w["hook"], "tool": "send", "mode": "allow"}]}
    job = client.post("/api/policies", json=tools, headers=admin).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": w["agent"]}, headers=admin)

    everything = client.get("/api/policies/overview", headers=admin).json()
    airways = client.get("/api/policies/overview", params={"graph": "airways"}, headers=admin).json()
    nowhere = client.get("/api/policies/overview", params={"graph": "nowhere"}, headers=admin)

    counts = {p["name"]: p["models"][0]["field_count"] for p in airways["policies"] if p["models"]}
    assert counts["Routes less"] == counts["Routes"] - 1 > 0
    assert (refused.status_code, refused.json()["code"]) == (422, "policy.invalid")  # Which records on a Sealed field
    assert clash == [{"graph": "airways", "type": "AirRoutes.airport", "property": "code", "target": sealed["target"]}]
    assert kept == []  # Hidden keeps the filter
    routes = next(p for p in airways["policies"] if p["id"] == whole)["models"][0]
    assert len(routes["fields"]) == min(20, routes["field_count"])
    assert {p["name"] for p in airways["policies"]} == {"Metadata only", "Routes", "Routes less"}
    assert "Pager" in {a["name"] for a in everything["agents"]}
    assert "Pager" not in {a["name"] for a in airways["agents"]}  # its job reaches no model in airways
    assert len(airways["destinations"]) == len(everything["destinations"])
    assert nowhere.status_code == 404
    # the Graph chips count every policy, whatever the filter: the built-in covers every Graph
    assert everything["graphs"] == airways["graphs"] == [{"graph": "airways", "policies": 3}]
    assert (everything["total"], airways["total"]) == (4, 4)
    models = client.get("/api/graphs/airways/models", headers=admin).json()
    assert all(m["fields"] > 0 for m in models)


def test_check_access_reads_every_graph_of_the_job_and_a_write_is_the_agents_alone(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)
    _airroutes(client, settings, admin, "grace")
    model = {"graph": "airways", "model": "AirRoutes", "default_level": "readable"}
    paths = [{"connection_id": w["hook"], "path": "drafts/**", "access": "read_write"}]
    job = client.post("/api/policies", json={"name": "Routes", "models": [model], "paths": paths}, headers=admin)
    client.post(f"/api/policies/{job.json()['id']}/attachments", json={"agent_id": w["agent"]}, headers=admin)

    out = client.get("/api/policies/check", params={"agent": w["agent"], "destination": w["llm"]}, headers=admin)

    fields = out.json()["fields"]
    assert fields and {f["graph"] for f in fields} == {"airways"}
    assert {f["used"] for f in fields} == {0}
    assert [(p["path"], p["cap"], p["gets"], p["limited_by"]) for p in out.json()["paths"]] == [
        ("drafts/**", "none", "read_write", None)
    ]


def test_moving_an_agent_names_what_changes_and_a_cloud_llm_needs_a_fresh_sign_in(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    stale = {
        "Authorization": "Bearer "
        + client.post("/api/auth/api-keys", json={"name": "script"}, headers=admin).json()["key"]
    }
    w = _world(client, admin)
    _airroutes(client, settings, admin, "grace")
    body = {"name": "cloud", "kind": "openai-compatible", "config": {"url": "https://example.com/v1"}}
    cloud = client.post("/api/connections", json=body, headers=admin).json()["id"]
    model = {"graph": "airways", "model": "AirRoutes", "default_level": "readable"}
    routes = client.post("/api/policies", json={"name": "Routes", "models": [model]}, headers=admin).json()["id"]
    client.post(f"/api/policies/{routes}/attachments", json={"agent_id": w["agent"]}, headers=admin)
    client.post(f"/api/policies/{routes}/attachments", json={"connection_id": cloud}, headers=admin)
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": w["llm"]}, headers=admin)

    moved = client.get(
        "/api/policies/move", params={"agent": w["agent"], "to": cloud, "llm": "gpt-x"}, headers=admin
    ).json()
    agent = {"name": "Pager", "instructions": "Send an alert.", "connection_id": cloud, "llm": "gpt-x"}
    unchecked = client.put(f"/api/agents/{w['agent']}", json=agent, headers=stale)

    assert (moved["now"]["destination"], moved["now"]["cap"]) == ("lab", "Metadata only")
    assert (moved["after"]["destination"], moved["after"]["private"], moved["after"]["cap"]) == (
        "cloud",
        False,
        "Routes",
    )
    assert moved["fields"] and {(f["now"], f["after"]) for f in moved["fields"]} == {("metadata_only", "readable")}
    assert moved["fresh"] is True
    assert (unchecked.status_code, unchecked.json()["code"]) == (401, "auth.reauth_required")


def test_raising_a_cap_names_who_gains_a_path_and_who_gains_nothing_and_why(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    w = _world(client, admin)
    store = w["hook"]
    job = {
        "name": "Cases",
        "paths": [{"connection_id": store, "path": "cases/**", "access": "read"}],
        "tools": [{"connection_id": w["hook"], "tool": "send", "mode": "allow"}],
    }
    cases = client.post("/api/policies", json=job, headers=admin).json()["id"]
    client.post(f"/api/policies/{cases}/attachments", json={"agent_id": w["agent"]}, headers=admin)
    idle = client.post("/api/agents", json={"name": "Idle"}, headers=admin).json()["id"]
    empty = client.post("/api/policies", json={"name": "Empty"}, headers=admin).json()["id"]
    client.post(f"/api/policies/{empty}/attachments", json={"agent_id": idle}, headers=admin)
    cap = client.post("/api/policies", json={"name": "Cloud safe"}, headers=admin).json()["id"]
    for destination in (w["llm"], w["hook"]):
        client.post(f"/api/policies/{cap}/attachments", json={"connection_id": destination}, headers=admin)
    raised = {"name": "Cloud safe", "paths": [{"connection_id": store, "path": "cases/**/sheet.pdf", "access": "read"}]}

    gains = client.post(f"/api/policies/{cap}/impact", json=raised, headers=admin).json()["gains"]

    rows = {(g["agent"], g["destination"]): g for g in gains}
    assert set(rows) == {("Idle", "lab"), ("Pager", "lab"), ("Pager", "alerts")}
    assert [(p["path"], p["job_path"], p["files"]) for p in rows["Pager", "lab"]["paths"]] == [
        ("cases/**/sheet.pdf", "cases/**", None)
    ]
    assert [p["path"] for p in rows["Pager", "alerts"]["paths"]] == ["cases/**/sheet.pdf"]
    assert rows["Pager", "lab"]["held"] == rows["Pager", "alerts"]["held"] == rows["Idle", "lab"]["paths"] == []
    assert [(h["target"], h["by"], h["policy"]) for h in rows["Idle", "lab"]["held"]] == [(None, "job", "Empty")]


def test_which_records_on_a_property_the_type_lacks_or_an_op_it_does_not_take_is_refused(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    _airroutes(client, settings, admin, "grace")
    model = {"graph": "airways", "model": "AirRoutes", "default_level": "readable"}

    def made(where: list[dict]) -> tuple[int, str]:
        records = [{"graph": "airways", "type": "AirRoutes.airport", "where": where}]
        out = client.post("/api/policies", json={"name": "Some", "models": [model], "records": records}, headers=admin)
        return out.status_code, out.json().get("code", "")

    assert made([{"property": "nope", "op": "eq", "value": "x"}]) == (422, "policy.invalid")
    assert made([{"property": "elev", "op": "contains", "value": "1"}]) == (422, "policy.invalid")
    assert made([{"property": "code", "op": "eq", "value": "LHR"}])[0] == 201
