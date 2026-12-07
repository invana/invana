"""The JanusGraph connector: Gremlin, over JanusGraph Server.

Indexes go through JanusGraph's management API, which no traversal reaches, so
they are read by a fixed Groovy script. Invana only reads them.

Its package's manifest names it; the engine imports it on first use.
"""

import asyncio
from typing import Any

from gremlin_python.driver.client import Client
from gremlin_python.driver.protocol import GremlinServerError
from invana.backend.connectors.sources.graph.base import IndexInfo, IndexKind
from invana.backend.connectors.sources.graph.gremlin import GremlinConnector
from invana.backend.core.errors import SourceRefused, SourceUnavailable
from pydantic import BaseModel

SCRIPT_TIMEOUT_MS = 180_000  # building and reindexing can outlast the server's default

LIST = """
import org.apache.tinkerpop.gremlin.structure.Vertex
mgmt = graph.openManagement()
found = mgmt.getGraphIndexes(Vertex.class)
  .findAll { it.isCompositeIndex() && it.getBaseIndex().hasSchemaTypeConstraint() }
  .collect { [it.name(), it.getBaseIndex().getSchemaTypeConstraint().name(),
              it.getFieldKeys().collect { k -> k.name() }, it.isUnique()] }
mgmt.rollback()
found
"""


class JanusGraphConnector(GremlinConnector):
    """JanusGraph, a distributed graph database, over Gremlin Server."""

    def __init__(self, config: BaseModel) -> None:
        super().__init__(config)
        self._client: Client | None = None

    async def close(self) -> None:
        if self._client is not None:
            await asyncio.to_thread(self._client.close)
            self._client = None
        await super().close()

    def _submit_sync(self, script: str, bindings: dict[str, Any]) -> list[Any]:
        if self._client is None:
            password = self.config.password.get_secret_value() if self.config.password else ""
            self._client = Client(
                self.config.url, self.config.traversal_source, username=self.config.username or "", password=password
            )
        options = {"evaluationTimeout": SCRIPT_TIMEOUT_MS}
        return self._client.submit(script, bindings, request_options=options).all().result()

    async def submit(self, script: str, **bindings: Any) -> list[Any]:
        """Run one of this module's management scripts; errors map as ``run``'s do."""
        try:
            return await asyncio.to_thread(self._submit_sync, script, bindings)
        except GremlinServerError as error:
            raise SourceRefused(f"{self.manifest.title} refused the request: {error}") from error
        except Exception as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error}") from error

    async def indexes(self) -> list[IndexInfo]:
        rows = await self.submit(LIST)
        found = [
            IndexInfo(label=label, keys=tuple(keys), kind=IndexKind.UNIQUE if unique else IndexKind.RANGE, name=name)
            for name, label, keys, unique in rows
        ]
        return sorted(found, key=lambda i: (i.label, i.keys, i.kind))
