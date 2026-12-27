"""A call an MCP server refuses in its protocol is refused in its words, whatever it answered to the GET stream."""

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from invana.backend.connectors.registry import connector_registry
from invana.backend.core.errors import SourceRefused


@pytest.fixture
def no_stream(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, threading.Event]]:
    """A server with sessions and no GET stream (405), which refuses each call once the stream was turned away."""
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    turned_away = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, status: int, body: bytes = b"") -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Mcp-Session-Id", "one")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            answer = {"jsonrpc": "2.0", "id": message.get("id")}
            if message["method"] == "initialize":
                answer["result"] = {
                    "protocolVersion": message["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "flights", "version": "1"},
                }
            elif "id" in message:
                turned_away.wait(5)
                answer["error"] = {"code": -32602, "message": "BA1 is not a flight code."}
            else:
                self._answer(202)
                return
            self._answer(200, json.dumps(answer).encode())

        def do_GET(self) -> None:
            self._answer(405)
            turned_away.set()

        do_DELETE = do_GET

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/mcp", turned_away
    server.shutdown()


def test_a_call_refused_in_the_protocol_shows_what_the_server_said(no_stream: tuple[str, threading.Event]) -> None:
    url, turned_away = no_stream
    settings = {"url": url, "auth": "key", "api_key": "any"}
    connector = connector_registry.get("mcp-server").connector().from_values(settings)

    with pytest.raises(SourceRefused, match="BA1 is not a flight code"):
        asyncio.run(connector.call("find_flight", {"code": "BA1"}))
    assert turned_away.is_set()
