"""An MCP connection signs in with OAuth only: start, callback, refresh, sign out, and what is refused.

Runs against the test MCP server (``tests/mcp_server.py``), which is its own
authorization server and approves every sign-in at once.
"""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from invana.backend.access.roles import Role
from tests.api.sign_in import follow, sign_in
from tests.api.test_connections import _bearer
from tests.conftest import Account
from tests.mcp_server import McpTestServer, start_mcp_server


@pytest.fixture
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")


@pytest.fixture
def server(loopback: None) -> Iterator[McpTestServer]:
    started = start_mcp_server()
    yield started
    started.stop()


def test_unsaved_settings_sign_in_check_and_save_and_no_route_returns_a_token(
    server: McpTestServer, client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    settings = {"url": server.url}

    pending = sign_in(client, admin, {"kind": "mcp-server", "url": server.url})
    state = client.get(f"/api/connections/oauth/{pending}", headers=admin).json()
    checked = client.post(
        "/api/connectors/mcp-server/check", params={"oauth_pending_id": pending}, json=settings, headers=admin
    ).json()
    unchecked = client.post("/api/connectors/mcp-server/check", json=settings, headers=admin).json()
    saved = client.post(
        "/api/connections",
        json={"name": "flights", "kind": "mcp-server", "config": settings, "oauth_pending_id": pending},
        headers=admin,
    )
    connection = f"/api/connections/{saved.json()['id']}"
    tools = client.get(f"{connection}/tools", headers=admin).json()["tools"]
    reused = client.post(
        "/api/connections",
        json={"name": "again", "kind": "mcp-server", "config": settings, "oauth_pending_id": pending},
        headers=admin,
    )
    created = client.get("/api/access/events", params={"action": "connection_created"}, headers=admin).json()

    assert state == {"status": "signed_in", "account": "127.0.0.1", "error": None}
    assert checked["ok"] and checked["version"] == "flights 1.0.0"
    assert not unchecked["ok"] and "not signed in" in unchecked["error"]
    assert saved.json()["sign_in"]["account"] == "127.0.0.1"
    assert saved.json()["sign_in"]["status"] == "signed_in"
    assert {t["name"] for t in tools} == {"find_flight", "cancel_flight"}
    assert reused.status_code == 404  # a pending sign-in is spent by its Save
    assert created["events"][0]["detail"]["sign_in"] == {"account": "127.0.0.1"}
    approver = server.approver
    assert approver is not None
    for token in approver.access:
        assert token not in saved.text + str(created) + str(client.get("/api/connections", headers=admin).json())


def test_a_saved_connection_signs_in_and_out_and_out_means_refused(
    server: McpTestServer, client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    body = {"name": "flights", "kind": "mcp-server", "config": {"url": server.url}}
    connection = f"/api/connections/{client.post('/api/connections', json=body, headers=admin).json()['id']}"
    connection_id = connection.rsplit("/", 1)[1]

    before = client.post(f"{connection}/check", headers=admin).json()
    sign_in(client, admin, {"connection_id": connection_id})
    signed_in = client.get("/api/connections", headers=admin).json()[0]["sign_in"]
    during = client.post(f"{connection}/check", headers=admin).json()
    out = client.delete(f"{connection}/oauth", headers=admin).json()
    after = client.post(f"{connection}/check", headers=admin).json()
    updated = client.get("/api/access/events", params={"action": "connection_updated"}, headers=admin).json()

    assert not before["ok"] and "not signed in" in before["error"]
    assert signed_in["account"] == "127.0.0.1" and signed_in["scopes"] == ["flights"]
    assert during["ok"]
    assert out == {"revoked": True}
    assert server.approver is not None and server.approver.access == {}  # revoked at the server
    assert not after["ok"] and "not signed in" in after["error"]
    assert [e["detail"].get("sign_out") or e["detail"].get("sign_in") for e in updated["events"]] == [
        {"revoked": True},
        {"account": "127.0.0.1"},
    ]


def test_an_expiring_token_is_refreshed_and_a_refused_one_is_renewed_once(
    loopback: None, client: TestClient, add_user: Callable[..., Account]
) -> None:
    server = start_mcp_server(token_seconds=30)  # under a minute: every use refreshes first
    try:
        admin = _bearer(client, add_user("grace", role=Role.ADMIN))
        pending = sign_in(client, admin, {"kind": "mcp-server", "url": server.url})
        body = {"name": "flights", "kind": "mcp-server", "config": {"url": server.url}, "oauth_pending_id": pending}
        tools = f"/api/connections/{client.post('/api/connections', json=body, headers=admin).json()['id']}/tools"
        approver = server.approver
        assert approver is not None

        first = client.get(tools, headers=admin)
        issued = approver.issued
        approver.token_seconds = 3600
        client.get(tools, headers=admin)  # refreshed once more, now to a long-lived token
        approver.expire_access_tokens()  # the server refuses it: a 401, one refresh, the call again
        after_401 = client.get(tools, headers=admin)
        approver.refresh.clear()  # no refresh token works any more
        approver.expire_access_tokens()
        refused = client.get(tools, headers=admin)
        listed = client.get("/api/connections", headers=admin).json()[0]["sign_in"]
    finally:
        server.stop()

    assert first.status_code == 200 and issued == 2  # the sign-in, then a refresh before the first call
    assert after_401.status_code == 200 and approver.issued == 4
    assert refused.status_code == 502 and "must sign in again" in refused.json()["detail"]
    assert listed["status"] == "sign_in_again"


def test_a_stale_state_and_a_server_without_oauth_are_refused(
    server: McpTestServer, loopback: None, client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    open_server = start_mcp_server(oauth=False)
    try:
        without_oauth = client.post(
            "/api/connections/oauth/start", json={"kind": "mcp-server", "url": open_server.url}, headers=admin
        )
    finally:
        open_server.stop()
    started = client.post("/api/connections/oauth/start", json={"kind": "mcp-server", "url": server.url}, headers=admin)
    first = follow(client, started.json()["authorize_url"])
    again = follow(client, started.json()["authorize_url"])
    unknown = client.get("/api/oauth/callback", params={"state": "made-up", "code": "x"})
    other = _bearer(client, add_user("hopper", role=Role.ADMIN))
    not_theirs = client.get(f"/api/connections/oauth/{started.json()['pending_id']}", headers=other)

    assert without_oauth.status_code == 422 and "offers no OAuth" in without_oauth.json()["detail"]
    assert (first.status_code, again.status_code, unknown.status_code) == (200, 400, 400)
    assert "unknown, already used or expired" in unknown.text
    assert not_theirs.status_code == 404
