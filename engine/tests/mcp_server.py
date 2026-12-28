"""A real MCP server for the tests: one read tool, one destructive tool, signed in with OAuth.

Built with the SDK's own server and its server-side OAuth: the server is its own
authorization server, with client registration, PKCE, refresh and revocation,
and it approves every authorization at once, so a test (or a browser) following
the authorization URL lands straight on the redirect URI with a code. Served
over streamable HTTP by uvicorn in a thread on a free local port::

    server = start_mcp_server()                    # server.url: http://127.0.0.1:<port>/mcp
    server.issued                                  # access tokens handed out so far
    server.stop()

``start_mcp_server(oauth=False)`` serves the same tools to anyone, without OAuth;
``token_seconds`` sets how long an access token lives.
"""

import asyncio
import secrets
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import uvicorn
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from mcp.types import ToolAnnotations

SCOPE = "flights"
ACCOUNT = "ada@example.com"


def free_port() -> int:
    """A local port nothing listens on yet."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Approver:
    """An in-memory authorization server that approves every sign-in as ``ACCOUNT``."""

    token_seconds: int
    resource: str  # this server's MCP endpoint, which its tokens are bound to
    issued: int = 0
    clients: dict[str, OAuthClientInformationFull] = field(default_factory=dict)
    codes: dict[str, AuthorizationCode] = field(default_factory=dict)
    access: dict[str, AccessToken] = field(default_factory=dict)
    refresh: dict[str, RefreshToken] = field(default_factory=dict)
    pairs: dict[str, str] = field(default_factory=dict)  # refresh token → its access token

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return self.clients.get(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        self.clients[client_info.client_id or ""] = client_info

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        code = secrets.token_urlsafe(16)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [SCOPE],
            expires_at=time.time() + 300,
            client_id=client.client_id or "",
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=ACCOUNT,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client: OAuthClientInformationFull, code: str) -> AuthorizationCode | None:
        found = self.codes.get(code)
        return found if found and found.client_id == client.client_id else None

    def _issue(self, client_id: str, scopes: list[str], resource: str | None) -> OAuthToken:
        self.issued += 1
        access, refresh = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        expires = int(time.time()) + self.token_seconds
        self.access[access] = AccessToken(
            token=access, client_id=client_id, scopes=scopes, expires_at=expires, resource=resource, subject=ACCOUNT
        )
        self.refresh[refresh] = RefreshToken(token=refresh, client_id=client_id, scopes=scopes, resource=resource)
        self.pairs[refresh] = access
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=self.token_seconds,
            refresh_token=refresh,
            scope=" ".join(scopes),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        self.codes.pop(authorization_code.code, None)
        return self._issue(client.client_id or "", authorization_code.scopes, authorization_code.resource)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        found = self.refresh.get(refresh_token)
        return found if found and found.client_id == client.client_id else None

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        await self.revoke_token(refresh_token)  # rotated: a refresh token is spent once
        return self._issue(client.client_id or "", scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token: str) -> AccessToken | None:
        found = self.access.get(token)
        return found if found and (found.expires_at or 0) > time.time() else None

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        if isinstance(token, RefreshToken):
            self.access.pop(self.pairs.pop(token.token, ""), None)
            self.refresh.pop(token.token, None)
            return
        self.access.pop(token.token, None)
        for refresh, access in list(self.pairs.items()):
            if access == token.token:
                self.refresh.pop(refresh, None)
                self.pairs.pop(refresh, None)

    def mint(self) -> str:
        """An access token issued straight to a test client, for tests of the connector alone."""
        return self._issue("test-client", [SCOPE], self.resource).access_token

    def expire_access_tokens(self) -> None:
        """Make every access token refused, as if it had run out; refresh tokens still work."""
        self.access.clear()


def _flights(base: str, approver: Approver | None) -> MCPServer:
    auth = (
        AuthSettings(
            issuer_url=base,
            resource_server_url=f"{base}/mcp",
            validate_token_resource=True,
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]
            ),
            revocation_options=RevocationOptions(enabled=True),
            required_scopes=[SCOPE],
        )
        if approver
        else None
    )
    server = MCPServer("flights", version="1.0.0", auth_server_provider=approver, auth=auth)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    async def find_flight(code: str) -> dict[str, str]:
        """Find a flight by its code."""
        if code == "SLOW":
            await asyncio.sleep(3)  # longer than a test lets a call take
        return {"code": code, "from": "LHR", "to": "JFK"}

    @server.tool(annotations=ToolAnnotations(destructive_hint=True))
    def cancel_flight(code: str) -> str:
        """Cancel a flight."""
        return f"cancelled {code}"

    return server


@dataclass
class McpTestServer:
    """A running test server: its URL, its authorization server (None without OAuth), and how to stop it."""

    url: str
    approver: Approver | None
    stop: Callable[[], None]


def start_mcp_server(port: int | None = None, *, oauth: bool = True, token_seconds: int = 3600) -> McpTestServer:
    """Start the server on ``port`` (a free one by default) and return it once it listens."""
    port = port or free_port()
    base = f"http://127.0.0.1:{port}"
    approver = Approver(token_seconds, f"{base}/mcp") if oauth else None
    app = _flights(base, approver).streamable_http_app(stateless_http=True, json_response=True)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)

    def stop() -> None:
        server.should_exit = True
        thread.join(5)

    return McpTestServer(f"{base}/mcp", approver, stop)


if __name__ == "__main__":
    # Serve until stopped, for Studio's end-to-end specs: python -m tests.mcp_server 8199
    import sys

    print(start_mcp_server(int(sys.argv[1]) if len(sys.argv) > 1 else None).url, flush=True)
    threading.Event().wait()
