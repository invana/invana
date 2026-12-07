"""The ArcadeDB connector: Gremlin, through ArcadeDB's Gremlin Server plugin.

Indexes are not reachable from a traversal, so they are read through ArcadeDB's own
SQL over its HTTP API (``POST /api/v1/command/<database>``). ArcadeDB keeps one index
per property set and names it itself (``airport[code]``); a range index is
``NOTUNIQUE``, a text index ``FULL_TEXT``. Invana only reads them.

Its package's manifest names it; the engine imports it on first use.
"""

from typing import Any
from urllib.parse import quote as urlquote
from urllib.parse import urlsplit

import httpx2
from invana.backend.connectors.sources.graph.base import IndexInfo, IndexKind
from invana.backend.connectors.sources.graph.gremlin import GremlinConnectionSettings, GremlinConnector
from invana.backend.core.errors import SourceRefused, SourceUnavailable
from pydantic import Field

HTTP_PORT = 2480
HTTP_TIMEOUT_SECONDS = 120


class ArcadeDBConnectionSettings(GremlinConnectionSettings):
    """The Gremlin endpoint, and ArcadeDB's HTTP API for schema commands."""

    http_url: str | None = Field(
        default=None,
        title="HTTP URL",
        description="ArcadeDB's HTTP API, for indexes. Empty for the Gremlin host on port 2480.",
    )
    database: str = Field(default="graph", title="Database", description="The database the Gremlin plugin serves.")


class ArcadeDBConnector(GremlinConnector):
    """ArcadeDB, a multi-model database, through its Gremlin Server plugin."""

    config: ArcadeDBConnectionSettings

    @property
    def http_base(self) -> str:
        """The HTTP API's root, from ``http_url`` or the Gremlin URL's host."""
        if self.config.http_url:
            return self.config.http_url.rstrip("/")
        parts = urlsplit(self.config.url)
        scheme = "https" if parts.scheme == "wss" else "http"
        return f"{scheme}://{parts.hostname}:{HTTP_PORT}"

    async def sql(self, command: str) -> list[dict[str, Any]]:
        """Run one SQL command through the HTTP API and return its result rows."""
        url = f"{self.http_base}/api/v1/command/{urlquote(self.config.database)}"
        password = self.config.password.get_secret_value() if self.config.password else ""
        try:
            async with httpx2.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    url,
                    json={"language": "sql", "command": command},
                    auth=(self.config.username or "", password),
                )
        except httpx2.TransportError as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error}") from error
        if response.is_error:
            try:
                body = response.json()
                message = body.get("detail") or body.get("error") or response.text
            except ValueError:
                message = response.text
            raise SourceRefused(f"{self.manifest.title} refused the request: {message}")
        return (response.json() if response.content else {}).get("result", [])

    async def indexes(self) -> list[IndexInfo]:
        types = await self.sql("SELECT name, type FROM schema:types")
        vertex_types = {r["name"] for r in types if r["type"] == "vertex"}
        found = []
        for r in await self.sql("SELECT name, typeName, indexType, unique, properties FROM schema:indexes"):
            if "[" not in r["name"] or r["typeName"] not in vertex_types:
                continue  # a bucket's own index, or one on an edge or document type
            kind = IndexKind.TEXT if r["indexType"] == "FULL_TEXT" else IndexKind.UNIQUE if r["unique"] else None
            keys = tuple(k for group in r["properties"] for k in (group if isinstance(group, list) else [group]))
            found.append(IndexInfo(label=r["typeName"], keys=keys, kind=kind or IndexKind.RANGE, name=r["name"]))
        return sorted(found, key=lambda i: (i.label, i.keys, i.kind))
