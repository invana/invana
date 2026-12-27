"""A connection's tools: whether each is on, what it covers and uses it, and recording each call.

Runs against a real MCP server the test starts (``tests/mcp_server.py``), a mail server and a webhook receiver
that refuse what they are sent, and Neo4j from the e2e databases.
"""

import socketserver
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.record.recorder import AccessAction, AccessEvent
from tests.api.sign_in import sign_in
from tests.api.test_connections import NEO4J, _bearer
from tests.conftest import Account
from tests.mcp_server import start_mcp_server


@pytest.fixture
def flights(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    server = start_mcp_server()
    yield server.url
    server.stop()


def _connect(client: TestClient, owner: dict[str, str], url: str) -> str:
    pending = sign_in(client, owner, {"kind": "mcp-server", "url": url})
    body = {"name": "flights", "kind": "mcp-server", "config": {"url": url}, "oauth_pending_id": pending}
    return f"/api/connections/{client.post('/api/connections', json=body, headers=owner).json()['id']}/tools"


def _switches(listed: list[dict[str, Any]]) -> dict[str, bool]:
    return {t["name"]: t["on"] for t in listed}


def _serve(server: socketserver.BaseServer) -> None:
    threading.Thread(target=server.serve_forever, daemon=True).start()


@pytest.fixture
def refusing_mail(monkeypatch: pytest.MonkeyPatch) -> Iterator[int]:
    """An SMTP server that signs anyone in and refuses every recipient, naming the address; yields its port."""
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")

    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.wfile.write(b"220 ready\r\n")
            for line in self.rfile:
                command = line[:4].upper()
                if command == b"EHLO":
                    reply = b"250-local\r\n250 AUTH PLAIN"
                elif command == b"AUTH":
                    reply = b"235 signed in"
                elif command == b"RCPT":
                    address = line.partition(b"<")[2].partition(b">")[0]
                    reply = b"550 5.1.1 <" + address + b">: Recipient address rejected"
                elif command == b"QUIT":
                    self.wfile.write(b"221 bye\r\n")
                    return
                else:
                    reply = b"250 ok"
                self.wfile.write(reply + b"\r\n")

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler) as server:
        _serve(server)
        yield server.server_address[1]
        server.shutdown()


@pytest.fixture
def refusing_receiver(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A webhook receiver that refuses every event, repeating what it was sent."""
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = b"Cannot accept " + self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(422)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        _serve(server)
        yield f"http://127.0.0.1:{server.server_port}/events"
        server.shutdown()


def _call_refused(
    client: TestClient, owner: dict[str, str], kind: str, config: dict[str, Any], tool: str, arguments: dict[str, Any]
) -> tuple[str, dict[str, Any], str]:
    """Connect, switch ``tool`` on and call it: what the caller is told, the listed call, and all that was recorded."""
    created = client.post("/api/connections", json={"name": kind, "kind": kind, "config": config}, headers=owner)
    tools = f"/api/connections/{created.json()['id']}/tools"
    client.patch(tools, json={"access": {tool: True}}, headers=owner)

    answer = client.post(f"{tools}/{tool}/call", json=arguments, headers=owner)
    assert answer.status_code == 502 and answer.json()["code"] == "source_refused"
    [call] = client.get("/api/access/tool-calls", headers=owner).json()["calls"]
    opened = client.get(f"/api/access/tool-calls/{call['id']}", headers=owner).json()

    async def stored() -> str:
        async with client.app.state.database.session() as session:
            found = select(AccessEvent).where(AccessEvent.action == AccessAction.TOOL_CALLED)
            event = (await session.scalars(found)).one()
            return f"{event.error} {event.detail}"

    return answer.json()["detail"], opened, f"{call} {opened} {client.portal.call(stored)}"


def test_a_refused_mail_is_recorded_without_the_recipients_address(
    refusing_mail: int, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    config = {
        "smtp_host": "127.0.0.1",
        "smtp_port": refusing_mail,
        "smtp_security": "none",
        "username": "grace@example.com",
        "password": "secret",
    }
    arguments = {"to": ["linus@private.example"], "subject": "Severance terms", "body": "Friday is the last day."}

    told, call, recorded = _call_refused(client, owner, "email", config, "send_email", arguments)

    assert "linus@private.example" in told  # the caller still reads the server's own words
    assert call["outcome"] == "failed" and call["error"]
    assert call["argument_keys"] == ["body", "subject", "to"]
    assert not [v for v in ("linus@private.example", "Severance terms", "Friday is the last day.") if v in recorded]


def test_a_refusal_that_repeats_the_payload_is_recorded_without_its_values(
    refusing_receiver: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    arguments = {"event": "salary.changed", "payload": {"person": "linus@private.example", "amount": 918273}}

    told, call, recorded = _call_refused(client, owner, "webhook", {"url": refusing_receiver}, "send", arguments)

    assert "Cannot accept" in told and "linus@private.example" in told
    assert call["outcome"] == "failed" and call["error"]
    assert call["argument_keys"] == ["event", "payload"]
    assert not [v for v in ("salary.changed", "linus@private.example", "918273") if v in recorded]


def test_a_tool_is_called_once_it_is_switched_on_and_the_call_is_recorded_without_its_values(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    other = _bearer(client, add_user("ada"))
    tools = _connect(client, owner, flights)

    listed = client.get(tools, headers=owner).json()["tools"]
    refused = client.post(f"{tools}/find_flight/call", json={"code": "BA1"}, headers=owner)
    by_other = client.patch(tools, json={"access": {"find_flight": True}}, headers=other)
    changed = client.patch(tools, json={"access": {"find_flight": True}}, headers=owner).json()["changed"]
    called = client.post(f"{tools}/find_flight/call", json={"code": "BA1"}, headers=owner)
    calls = client.get("/api/access/tool-calls", headers=owner).json()["calls"]

    assert _switches(listed) == {"find_flight": False, "cancel_flight": False}  # an arbitrary server: off by default
    assert (refused.status_code, by_other.status_code, called.status_code) == (403, 404, 200)
    assert {(c["tool"], c["outcome"]) for c in calls} >= {("find_flight", "ok"), ("find_flight", "refused")}
    assert "BA1" not in str(calls)
    assert changed["by"] == "grace"


def test_a_destructive_tool_is_switched_like_any_other_and_switches_return_to_their_defaults(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    tools = _connect(client, owner, flights)

    unknown = client.patch(tools, json={"access": {"nosuch": True}}, headers=owner)
    switched = client.patch(tools, json={"access": {"cancel_flight": True}}, headers=owner).json()["tools"]
    called = client.post(f"{tools}/cancel_flight/call", json={"code": "BA1"}, headers=owner)
    reset = client.patch(tools, json={"access": None}, headers=owner).json()["tools"]

    assert unknown.status_code == 422
    assert next(t for t in switched if t["name"] == "cancel_flight")["destructive"] is True
    assert _switches(switched)["cancel_flight"] is True
    assert called.status_code == 200
    assert all(t["defaults"] for t in reset) and _switches(reset)["cancel_flight"] is False


def test_a_graph_lists_its_tools_with_what_each_covers_and_the_features_using_it(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner)

    tools = client.get(f"/api/connections/{created.json()['id']}/tools", headers=owner).json()
    listed = {t["name"]: t for t in tools["tools"]}
    schema = listed["read_schema"]
    drift = next(u for u in schema["used_by"] if u["feature"] == "drift")

    assert _switches(list(listed.values()))["profile_data"] is True and listed["read_schema"]["on"] is True
    assert schema["covers"] == [
        {"method": "schema", "summary": "Every node label and relationship type, with counts and property keys."}
    ]
    assert sorted(drift["also_needs"]) == ["list_indexes", "profile_data"]
