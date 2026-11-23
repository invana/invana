"""The built-in ``webhook`` kind posts signed events to a real local receiver."""

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.tools.builtin.webhook.connector import signature
from invana.backend.core.errors import SourceRefused, ValidationFailed

SECRET = "test-secret"
WebhookConnector = connector_registry.get("webhook").connector()


@pytest.fixture
def receiver() -> Iterator[tuple[str, list[dict]]]:
    """A receiver that checks each signature: 204 for a good one, 500 on /broken."""
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            stamp = self.headers["X-Invana-Timestamp"]
            good = self.headers["X-Invana-Signature"] == signature(SECRET, stamp, body)
            received.append({"good": good, **json.loads(body)})
            self.send_response(500 if self.path == "/broken" else 204)
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", received
    server.shutdown()


def test_an_event_arrives_signed(receiver: tuple[str, list[dict]]) -> None:
    url, received = receiver
    connector = WebhookConnector.from_values({"url": f"{url}/events", "secret": SECRET})

    async def run():
        return await connector.check(), await connector.call(
            "send", {"event": "decision.approved", "payload": {"id": 7}}
        )

    check, result = asyncio.run(run())

    assert check.ok
    assert not result.is_error and result.content[0].data == {"status": 204}
    [event] = received
    assert event["good"] and (event["event"], event["payload"]) == ("decision.approved", {"id": 7})


def test_a_refusing_receiver_bad_arguments_and_an_internal_address(receiver: tuple[str, list[dict]]) -> None:
    url, _ = receiver
    broken = WebhookConnector.from_values({"url": f"{url}/broken", "secret": SECRET})
    internal = WebhookConnector.from_values({"url": "http://10.0.0.5/hook"})

    with pytest.raises(SourceRefused, match="500"):
        asyncio.run(broken.call("send", {"event": "x", "payload": {}}))
    assert asyncio.run(broken.call("send", {"event": ""})).is_error
    with pytest.raises(ValidationFailed, match="INVANA_EGRESS_ALLOW"):
        asyncio.run(internal.call("send", {"event": "x", "payload": {}}))
    assert asyncio.run(internal.check()).ok is False
