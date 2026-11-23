"""The ArcadeDB connector: Gremlin, through ArcadeDB's Gremlin Server plugin.

Indexes are not reachable from a traversal, so they go through ArcadeDB's own
SQL over its HTTP API (``POST /api/v1/command/<database>``), with labels and keys
checked to be plain names. ArcadeDB keeps one index per property set and names it
itself (``airport[code]``); a range index is ``NOTUNIQUE``, a text index
``FULL_TEXT``; point indexes do not exist and are refused. An index needs its
properties declared, so a missing one is declared with the type its first value
has. ArcadeDB builds a unique index over repeating values by dropping the
repeats, so repeats are looked for first and refuse the index instead.

Its package's manifest names it; the engine imports it on first use.
"""

import asyncio
import base64
import json
import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import quote as urlquote
from urllib.parse import urlsplit

from invana.backend.connectors.sources.graph.base import AppliedChanges, IndexChange, IndexInfo, IndexKind
from invana.backend.connectors.sources.graph.gremlin import GremlinConnectionSettings, GremlinConnector
from invana.backend.core.errors import SourceRefused, SourceUnavailable, ValidationFailed
from pydantic import Field

SAFE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
HTTP_PORT = 2480
HTTP_TIMEOUT_SECONDS = 120
CREATE_KIND = {IndexKind.RANGE: "NOTUNIQUE", IndexKind.UNIQUE: "UNIQUE", IndexKind.TEXT: "FULL_TEXT"}
PROPERTY_TYPES = {bool: "BOOLEAN", int: "LONG", float: "DOUBLE"}  # anything else is STRING


class ArcadeDBConnectionSettings(GremlinConnectionSettings):
    """The Gremlin endpoint, and ArcadeDB's HTTP API for schema commands."""

    http_url: str | None = Field(
        default=None,
        title="HTTP URL",
        description="ArcadeDB's HTTP API, for indexes. Empty for the Gremlin host on port 2480.",
    )
    database: str = Field(default="graph", title="Database", description="The database the Gremlin plugin serves.")


def _q(name: str) -> str:
    if not SAFE_NAME.fullmatch(name):
        raise ValidationFailed(f"ArcadeDB indexes take types and properties of letters, digits and '_': {name!r}.")
    return f"`{name}`"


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

    def _sql_sync(self, command: str) -> list[dict[str, Any]]:
        url = f"{self.http_base}/api/v1/command/{urlquote(self.config.database)}"
        password = self.config.password.get_secret_value() if self.config.password else ""
        token = base64.b64encode(f"{self.config.username or ''}:{password}".encode()).decode()
        request = urllib.request.Request(
            url,
            data=json.dumps({"language": "sql", "command": command}).encode(),
            headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
                return json.loads(response.read() or b"{}").get("result", [])
        except urllib.error.HTTPError as error:
            body = error.read().decode(errors="replace")
            try:
                message = json.loads(body).get("detail") or json.loads(body).get("error") or body
            except ValueError:
                message = body
            raise SourceRefused(f"{self.manifest.title} refused the request: {message}") from error
        except (urllib.error.URLError, OSError) as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error}") from error

    async def sql(self, command: str) -> list[dict[str, Any]]:
        """Run one SQL command through the HTTP API and return its result rows."""
        return await asyncio.to_thread(self._sql_sync, command)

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

    async def apply_index_changes(self, changes: list[IndexChange]) -> AppliedChanges:
        return await self.apply_each(changes, self._apply)

    async def _apply(self, change: IndexChange) -> None:
        index = change.index
        label, keys = _q(index.label), [_q(k) for k in index.keys]
        if change.action == "drop":
            name = index.name or next((i.name for i in await self.indexes() if i.target == index.target), None)
            if name:
                await self.sql(f"DROP INDEX `{name.replace('`', '')}`")
            return
        if index.kind not in CREATE_KIND:
            raise ValidationFailed(f"ArcadeDB has no {index.kind.value} index.")
        await self.sql(f"CREATE VERTEX TYPE {label} IF NOT EXISTS")
        for key, quoted in zip(index.keys, keys, strict=True):
            await self._declare(label, key, quoted, text=index.kind == IndexKind.TEXT)
        if index.kind == IndexKind.UNIQUE:
            present = " AND ".join(f"{k} IS NOT NULL" for k in keys)
            grouped = ", ".join(keys)
            repeats = await self.sql(
                f"SELECT FROM (SELECT {grouped}, count(*) AS n FROM {label} WHERE {present} GROUP BY {grouped})"
                " WHERE n > 1 LIMIT 1"
            )
            if repeats:
                raise ValidationFailed(f"Values of {', '.join(index.keys)} repeat in {index.label}.")
        await self.sql(f"CREATE INDEX ON {label} ({', '.join(keys)}) {CREATE_KIND[index.kind]}")

    async def _declare(self, label: str, key: str, quoted: str, *, text: bool) -> None:
        """Declare a property that is not declared yet, typed like its first value."""
        kind = "STRING"
        if not text:
            first = await self.sql(f"SELECT {quoted} AS v FROM {label} WHERE {quoted} IS NOT NULL LIMIT 1")
            if first:
                kind = PROPERTY_TYPES.get(type(first[0]["v"]), "STRING")
        await self.sql(f"CREATE PROPERTY {label}.{quoted} IF NOT EXISTS {kind}")
