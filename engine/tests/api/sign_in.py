"""Signing a connection in the way a browser does: start, follow the authorization URL, land on the callback.

The test MCP server approves every authorization at once, so following its URL
without redirects gives the callback URL with the code and the state::

    pending_id = sign_in(client, owner, {"kind": "mcp-server", "url": server.url})
"""

from typing import Any
from urllib.parse import urlsplit

import httpx2
from fastapi.testclient import TestClient


def follow(client: TestClient, authorize_url: str) -> Any:
    """Open the authorization URL, as the owner's window would, and hand its redirect to the engine's callback."""
    location = httpx2.get(authorize_url, follow_redirects=False).headers["location"]
    return client.get(f"/api/oauth/callback?{urlsplit(location).query}")


def sign_in(client: TestClient, owner: dict[str, str], body: dict[str, Any]) -> str:
    """Start a sign-in, finish it at the callback, and return its pending id."""
    started = client.post("/api/connections/oauth/start", json=body, headers=owner).json()
    assert follow(client, started["authorize_url"]).status_code == 200
    return started["pending_id"]
