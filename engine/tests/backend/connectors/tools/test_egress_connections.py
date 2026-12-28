"""What a guarded connection refuses over SSL, and what it still does: try each address, and use the proxy.

The sockets are real and local; only the name lookup is stood in for.
"""

import asyncio
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx2
import pytest

from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.tools.egress import guarded
from invana.backend.core.errors import ValidationFailed

NAME = "moved.example.test"
PUBLIC = "8.8.8.8"
INSIDE = "127.0.0.1"


@pytest.fixture
def server() -> Iterator[HTTPServer]:
    """A local HTTP server that answers every GET with the target it was asked for."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = self.path.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            pass

    found = HTTPServer((INSIDE, 0), Handler)
    threading.Thread(target=found.serve_forever, daemon=True).start()
    yield found
    found.shutdown()
    found.server_close()


def resolve(monkeypatch: pytest.MonkeyPatch, *lookups: list[str]) -> None:
    """Answer each lookup of ``NAME`` with the next of ``lookups``, the last one from then on."""
    real = socket.getaddrinfo
    left = list(lookups)

    def lookup(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        if host != NAME:
            return real(host, port, *args, **kwargs)
        addresses = left.pop(0) if len(left) > 1 else left[0]
        return [entry for address in addresses for entry in real(address, port, *args, **kwargs)]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)


async def _get(url: str) -> str:
    async with guarded(httpx2.AsyncClient(timeout=5)) as client:
        return (await client.get(url)).text


@pytest.mark.parametrize("protocol", ["smtp", "imap"])
def test_mail_over_ssl_is_refused_when_its_name_moves_inside(
    protocol: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # away from a developer's own .env
    monkeypatch.delenv("INVANA_EGRESS_ALLOW", raising=False)
    resolve(monkeypatch, [PUBLIC], [INSIDE])
    with socket.create_server((INSIDE, 0)) as listener:
        listener.setblocking(False)
        port = listener.getsockname()[1]
        values: dict[str, Any] = {"username": "ada@example.com", "password": "testpassword", "smtp_security": "ssl"}
        if protocol == "smtp":
            values |= {"smtp_host": NAME, "smtp_port": port}
            call = ("send_email", {"to": ["ada@example.com"], "subject": "x", "body": "x"})
        else:
            values |= {"smtp_host": PUBLIC, "imap_host": NAME, "imap_port": port}
            call = ("search_mail", {})
        connector = connector_registry.get("email").connector().from_values(values)

        with pytest.raises(ValidationFailed, match="INVANA_EGRESS_ALLOW"):
            asyncio.run(connector.call(*call))
        with pytest.raises(BlockingIOError):  # nobody is waiting: nothing connected
            listener.accept()


def test_the_next_address_is_tried_when_one_does_not_answer(
    server: HTTPServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", NAME)
    monkeypatch.setenv("no_proxy", "*")
    resolve(monkeypatch, ["::1", INSIDE])  # the server listens on the second only

    assert asyncio.run(_get(f"http://{NAME}:{server.server_port}/reached")) == "/reached"


def test_a_proxy_set_in_the_environment_is_still_used(server: HTTPServer, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("no_proxy", "NO_PROXY", "HTTP_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", f"http://{INSIDE}:{server.server_port}")

    assert asyncio.run(_get(f"http://{NAME}/through")) == f"http://{NAME}/through"
