"""The egress rules hold at the connection itself, not only when the URL is looked at.

The servers are real and local. Only the name lookup is stood in for, as no test
can change what a real DNS server answers between two lookups.
"""

import asyncio
import socket
import threading
from collections.abc import Callable, Coroutine, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from invana_web.service import Service

from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.tools import oauth
from invana.backend.connectors.sources.tools.sign_in import StaticTokens
from invana.backend.core.config import get_settings
from invana.backend.core.errors import SourceRefused, ValidationFailed

NAME = "moved.example.test"
GATEWAY = "gateway.example.test"
PUBLIC = "8.8.8.8"
INSIDE = "127.0.0.1"


class Listener:
    """A local HTTP server that keeps every connection made to it, whatever is then said on it."""

    def __init__(self, redirect_to: str | None = None) -> None:
        reached: list[str] = []
        self.reached = reached

        class Server(ThreadingHTTPServer):
            def verify_request(self, request: Any, client_address: Any) -> bool:
                reached.append(client_address[0])
                return True

            def handle_error(self, request: Any, client_address: Any) -> None:
                pass

        class Handler(BaseHTTPRequestHandler):
            timeout = 1  # a mail client waits for a greeting: hang up on it

            def answer(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(307 if redirect_to else 204)
                if redirect_to:
                    self.send_header("Location", f"{redirect_to}{self.path}")
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = answer

            def log_message(self, *_: object) -> None:
                pass

        self.server = Server((INSIDE, 0), Handler)
        self.port: int = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def inside() -> Iterator[Listener]:
    """Something inside the network that nobody allowed."""
    listener = Listener()
    yield listener
    listener.stop()


@pytest.fixture(autouse=True)
def nothing_allowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # away from a developer's own .env
    monkeypatch.delenv("INVANA_EGRESS_ALLOW", raising=False)
    monkeypatch.setenv("NO_PROXY", "*")  # a proxy would look the name up itself
    monkeypatch.setenv("no_proxy", "*")


def resolve(monkeypatch: pytest.MonkeyPatch, names: dict[str, list[str]]) -> None:
    """Answer each of ``names`` with its addresses in turn, the last one from then on; other names as usual."""
    real = socket.getaddrinfo
    left = {name: list(addresses) for name, addresses in names.items()}

    def lookup(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name in left:
            host = left[name].pop(0) if len(left[name]) > 1 else left[name][0]
        return real(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)


def _connector(kind: str, values: dict[str, Any]) -> Any:
    return connector_registry.get(kind).connector().from_values(values)


async def _webhook(port: int) -> Any:
    connector = _connector("webhook", {"url": f"http://{NAME}:{port}/hook"})
    return await connector.call("send", {"event": "x", "payload": {}})


async def _mcp_server(port: int) -> Any:
    connector = _connector("mcp-server", {"url": f"http://{NAME}:{port}/mcp"})
    connector.tokens = StaticTokens("any")
    return await connector.tools()


async def _mcp_sign_in(port: int) -> Any:
    return await oauth.discover(f"http://{NAME}:{port}/mcp")


async def _openai_compatible(port: int) -> Any:
    return await _connector("openai-compatible", {"url": f"http://{NAME}:{port}/v1", "api_key": "k"}).llms()


async def _anthropic(port: int) -> Any:
    return await _connector("anthropic", {"url": f"http://{NAME}:{port}", "api_key": "k"}).llms()


async def _web_service(port: int) -> Any:
    return await Service(f"http://{NAME}:{port}", "crw", None, timeout=5).health()


def _mail(**values: Any) -> Any:
    return _connector(
        "email",
        {
            "smtp_security": "none",
            "imap_ssl": False,
            "username": "ada@example.com",
            "password": "testpassword",
            **values,
        },
    )


async def _smtp(port: int) -> Any:
    connector = _mail(smtp_host=NAME, smtp_port=port)
    return await connector.call("send_email", {"to": ["ada@example.com"], "subject": "x", "body": "x"})


async def _imap(port: int) -> Any:
    # the SMTP host is a public address, so the name is looked up for IMAP alone
    connector = _mail(smtp_host=PUBLIC, smtp_port=25, imap_host=NAME, imap_port=port)
    return await connector.call("search_mail", {})


@pytest.mark.parametrize(
    "use",
    [_webhook, _mcp_server, _mcp_sign_in, _openai_compatible, _anthropic, _web_service, _smtp, _imap],
    ids=lambda use: use.__name__.strip("_"),
)
def test_a_name_that_moves_inside_between_the_check_and_the_connection_is_refused(
    use: Callable[[int], Coroutine[Any, Any, Any]], inside: Listener, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolve(monkeypatch, {NAME: [PUBLIC, INSIDE]})

    with pytest.raises(Exception) as refusal:
        asyncio.run(use(inside.port))

    assert inside.reached == [], "the address inside was connected to"
    assert isinstance(refusal.value, ValidationFailed), repr(refusal.value)
    assert "INVANA_EGRESS_ALLOW" in str(refusal.value)


def test_a_saved_connection_whose_name_now_points_inside_is_refused(
    inside: Listener, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolve(monkeypatch, {NAME: [INSIDE]})

    with pytest.raises(ValidationFailed, match="INVANA_EGRESS_ALLOW"):
        asyncio.run(_webhook(inside.port))

    assert inside.reached == []


def test_a_host_allowed_by_name_is_still_reached_at_its_inside_address(
    inside: Listener, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", NAME)
    resolve(monkeypatch, {NAME: [INSIDE]})

    result = asyncio.run(_webhook(inside.port))

    assert result.content[0].data == {"status": 204}
    assert len(inside.reached) == 1


@pytest.fixture
def env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The ``.env`` of a working directory of its own, with the settings read afresh."""
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield tmp_path / ".env"
    get_settings.cache_clear()


def test_a_host_allowed_in_a_env_file_is_reached_at_its_inside_address(
    env_file: Path, inside: Listener, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file.write_text(f"INVANA_EGRESS_ALLOW={NAME}\n")
    resolve(monkeypatch, {NAME: [INSIDE]})

    result = asyncio.run(_webhook(inside.port))

    assert result.content[0].data == {"status": 204}
    assert len(inside.reached) == 1


def test_a_env_file_allows_only_the_hosts_it_lists(
    env_file: Path, inside: Listener, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file.write_text(f"INVANA_EGRESS_ALLOW={GATEWAY}\n")
    resolve(monkeypatch, {NAME: [INSIDE]})

    with pytest.raises(ValidationFailed, match="INVANA_EGRESS_ALLOW"):
        asyncio.run(_webhook(inside.port))

    assert inside.reached == []


def test_an_anthropic_gateway_cannot_redirect_inside(inside: Listener, monkeypatch: pytest.MonkeyPatch) -> None:
    gateway = Listener(redirect_to=f"http://{INSIDE}:{inside.port}")
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", GATEWAY)  # the gateway is allowed, where it points is not
    resolve(monkeypatch, {GATEWAY: [INSIDE]})
    connector = _connector("anthropic", {"url": f"http://{GATEWAY}:{gateway.port}", "api_key": "k"})

    try:
        with pytest.raises((ValidationFailed, SourceRefused)):  # not followed, or followed and refused
            asyncio.run(connector.llms())
    finally:
        gateway.stop()
        assert inside.reached == [], "the redirect was followed inside"

    assert gateway.reached
