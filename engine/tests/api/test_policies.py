"""Policy routes: a person makes, changes, attaches and deletes their own policies; showing more needs a fresh sign-in,
and every change is a ``policy_changed`` event.

Runs on the test Postgres alone: the tabs used are Tools (a webhook server) and an LLM provider's cap, so no graph
database is touched. Models and fields are covered by the compiled policy's tests.
"""

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.api.test_connections import _bearer
from tests.conftest import Account


def _connection(client: TestClient, admin: dict[str, str], name: str, kind: str, url: str) -> str:
    body = {"name": name, "kind": kind, "config": {"url": url}}
    return client.post("/api/connections", json=body, headers=admin).json()["id"]


def _api_key(client: TestClient, admin: dict[str, str]) -> dict[str, str]:
    """A credential that is never a fresh sign-in."""
    key = client.post("/api/auth/api-keys", json={"name": "script"}, headers=admin).json()["key"]
    return {"Authorization": f"Bearer {key}"}


def test_showing_more_needs_a_fresh_sign_in_narrowing_does_not_and_each_change_is_recorded(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))  # the access record is the admin's
    stale = _api_key(client, admin)
    hook = _connection(client, admin, "alerts", "webhook", "https://example.com/hook")
    body = {"name": "Alerts", "tools": [{"connection_id": hook, "tool": "send", "mode": "allow"}]}

    made = client.post("/api/policies", json=body, headers=admin)
    policy = f"/api/policies/{made.json()['id']}"
    narrowed = client.put(
        policy, json={**body, "tools": [{"connection_id": hook, "tool": "send", "mode": "deny"}]}, headers=stale
    )
    widened = client.put(policy, json=body, headers=stale)
    listed = client.get("/api/policies", headers=admin).json()
    events = client.get("/api/access/events", params={"action": "policy_changed"}, headers=admin).json()["events"]
    history = client.get(f"{policy}/history", headers=admin).json()
    by = client.get(policy, headers=admin).json()["changed_by"]

    assert made.status_code == 201
    assert made.json()["version"] == 1
    assert narrowed.status_code == 200
    assert narrowed.json()["version"] == 2
    assert widened.status_code == 401
    assert widened.json()["code"] == "auth.reauth_required"
    assert [p["name"] for p in listed] == ["Metadata only", "Alerts"]
    assert [(e["detail"]["change"], e["detail"]["showed_more"]) for e in events] == [
        ("changed", False),
        ("created", True),
    ]
    assert [(h["change"], h["by"], h["showed_more"]) for h in history] == [
        ("changed", "grace", False),
        ("created", "grace", True),
    ]
    assert by == "grace"


def test_fix_it_allows_one_tool_with_a_fresh_sign_in_and_counts_the_agents_that_share_it(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    stale = _api_key(client, admin)
    hook = _connection(client, admin, "alerts", "webhook", "https://example.com/hook")
    body = {"name": "Alerts", "tools": [{"connection_id": hook, "tool": "send", "mode": "deny"}]}
    policy = client.post("/api/policies", json=body, headers=admin).json()["id"]
    for name in ("Pager", "Paper"):
        agent = client.post("/api/agents", json={"name": name}, headers=admin).json()["id"]
        client.post(f"/api/policies/{policy}/attachments", json={"agent_id": agent}, headers=admin)
    allow = {"connection_id": hook, "tool": "send", "mode": "allow"}

    refused = client.post(f"/api/policies/{policy}/tools", json=allow, headers=stale)
    switched = client.post(f"/api/policies/{policy}/tools", json=allow, headers=admin)
    history = client.get(f"/api/policies/{policy}/history", headers=admin).json()

    assert (refused.status_code, refused.json()["code"]) == (401, "auth.reauth_required")
    assert switched.status_code == 200
    assert switched.json()["policy"]["tools"] == [{"connection_id": hook, "tool": "send", "mode": "allow"}]
    assert switched.json()["agents"] == 2
    assert (history[0]["change"], history[0]["showed_more"]) == ("changed", True)


def test_a_cap_attached_blocks_delete_until_detached_and_the_built_in_is_read_only(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    provider = _connection(client, admin, "lab", "ollama", "http://127.0.0.1:11435")
    policy = client.post("/api/policies", json={"name": "Lab cap"}, headers=admin).json()
    url = f"/api/policies/{policy['id']}"

    attached = client.post(f"{url}/attachments", json={"connection_id": provider}, headers=admin)
    blocked = client.delete(url, headers=admin)
    client.delete(f"{url}/attachments", params={"connection_id": provider}, headers=admin)
    deleted = client.delete(url, headers=admin)
    starter = client.get("/api/policies", headers=admin).json()[0]
    changed = client.put(f"/api/policies/{starter['id']}", json={"name": "Everything"}, headers=admin)

    assert [(a["kind"], a["name"], a["private"]) for a in attached.json()["attached"]] == [("cap", "lab", True)]
    assert (blocked.status_code, blocked.json()["code"]) == (409, "policy.in_use")
    assert deleted.status_code == 204
    assert [a["name"] for a in starter["attached"]] == []  # a new provider is not capped by the starter
    assert (changed.status_code, changed.json()["code"]) == (409, "policy.in_use")


def test_a_policy_is_its_persons_and_a_server_not_yours_is_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    grace = _bearer(client, add_user("grace"))
    ada = _bearer(client, add_user("ada"))
    theirs = _connection(client, ada, "adas-hook", "webhook", "https://example.com/hook")
    graces = client.post("/api/policies", json={"name": "Alerts"}, headers=grace).json()
    adas = client.post("/api/policies", json={"name": "Alerts"}, headers=ada)

    listed = client.get("/api/policies", headers=ada).json()
    mapped = client.get("/api/policies/overview", headers=ada).json()["policies"]
    read = client.get(f"/api/policies/{graces['id']}", headers=ada)
    changed = client.put(f"/api/policies/{graces['id']}", json={"name": "Mine"}, headers=ada)
    not_mine = client.post(
        "/api/policies",
        json={"name": "X", "tools": [{"connection_id": theirs, "tool": "send", "mode": "allow"}]},
        headers=grace,
    )

    assert adas.status_code == 201  # the same name, another person
    assert [p["name"] for p in listed] == ["Metadata only", "Alerts"]
    assert [p["id"] for p in listed][1] == adas.json()["id"]
    assert graces["id"] not in {p["id"] for p in mapped}
    assert (read.status_code, changed.status_code) == (404, 404)
    assert (not_mine.status_code, not_mine.json()["code"]) == (422, "policy.invalid")
