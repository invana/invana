"""The JanusGraph connector: Gremlin, over JanusGraph Server.

Indexes go through JanusGraph's management API, which no traversal reaches, so
they run as fixed Groovy scripts with the label, keys and index name passed as
bindings. A range or unique index is a composite index scoped to its vertex
label; text and point need a mixed index backend (Elasticsearch, Solr, Lucene),
which this connector does not set up, so they are refused. A unique index over
data that already repeats is refused before it is built. An index on keys that
already hold data is registered and reindexed before it is used.

Its package's manifest names it; the engine imports it on first use.
"""

import asyncio
import re
from typing import Any

from gremlin_python.driver.client import Client
from gremlin_python.driver.protocol import GremlinServerError
from invana.backend.connectors.sources.graph.base import AppliedChanges, IndexChange, IndexInfo, IndexKind
from invana.backend.connectors.sources.graph.gremlin import GremlinConnector
from invana.backend.core.errors import SourceRefused, SourceUnavailable, ValidationFailed
from pydantic import BaseModel

SAFE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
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

CREATE = """
import org.janusgraph.core.schema.*
import org.apache.tinkerpop.gremlin.structure.Vertex
import java.time.temporal.ChronoUnit
graph.tx().rollback()
mgmt = null
try {
mgmt = graph.openManagement()
if (mgmt.getGraphIndex(indexName) != null) { mgmt.rollback(); return 'exists' }
if (indexUnique) {
  repeats = g.V().hasLabel(indexLabel).toList()
    .groupBy { v -> indexKeys.collect { k -> v.property(k).isPresent() ? v.value(k) : null } }
    .any { k, vs -> vs.size() > 1 && !k.contains(null) }
  graph.tx().rollback()
  if (repeats) {
    mgmt.rollback()
    throw new IllegalArgumentException('values of ' + indexKeys + ' repeat in ' + indexLabel)
  }
}
vertexLabel = mgmt.getVertexLabel(indexLabel) ?: mgmt.makeVertexLabel(indexLabel).make()
builder = mgmt.buildIndex(indexName, Vertex.class)
fresh = true
indexKeys.each { k ->
  def propertyKey = mgmt.getPropertyKey(k)
  if (propertyKey == null) {
    propertyKey = mgmt.makePropertyKey(k).dataType(Object.class).make()
  } else {
    fresh = false
  }
  builder.addKey(propertyKey)
}
builder.indexOnly(vertexLabel)
if (indexUnique) { builder.unique() }
builder.buildCompositeIndex()
mgmt.commit()
if (!fresh) {
  mgmt = graph.openManagement()
  mgmt.updateIndex(mgmt.getGraphIndex(indexName), SchemaAction.REGISTER_INDEX).get()
  mgmt.commit()
  ManagementSystem.awaitGraphIndexStatus(graph, indexName).status(SchemaStatus.REGISTERED)
    .timeout(120, ChronoUnit.SECONDS).call()
  mgmt = graph.openManagement()
  mgmt.updateIndex(mgmt.getGraphIndex(indexName), SchemaAction.REINDEX).get()
  mgmt.commit()
}
'created'
} catch (e) {
  if (mgmt != null && mgmt.isOpen()) { mgmt.rollback() }
  graph.tx().rollback()
  throw e
}
"""

DROP = """
import org.janusgraph.core.schema.*
import java.time.temporal.ChronoUnit
def awaitStatus(status) {
  ManagementSystem.awaitGraphIndexStatus(graph, indexName).status(status).timeout(120, ChronoUnit.SECONDS).call()
}
def act(action) {
  def m = graph.openManagement()
  try {
    m.updateIndex(m.getGraphIndex(indexName), action).get()
    m.commit()
  } catch (e) {
    if (m.isOpen()) { m.rollback() }
    throw e
  }
}
graph.tx().rollback()
mgmt = graph.openManagement()
index = mgmt.getGraphIndex(indexName)
if (index == null) { mgmt.rollback(); return 'absent' }
indexStatus = index.getIndexStatus(index.getFieldKeys()[0])
mgmt.rollback()
if (indexStatus == SchemaStatus.INSTALLED) { act(SchemaAction.REGISTER_INDEX); awaitStatus(SchemaStatus.REGISTERED) }
if (indexStatus != SchemaStatus.DISABLED) { act(SchemaAction.DISABLE_INDEX); awaitStatus(SchemaStatus.DISABLED) }
act(SchemaAction.DISCARD_INDEX); awaitStatus(SchemaStatus.DISCARDED)
act(SchemaAction.DROP_INDEX)
'dropped'
"""


def _safe(name: str) -> str:
    if not SAFE_NAME.fullmatch(name):
        raise ValidationFailed(f"JanusGraph indexes take labels and keys of letters, digits and '_' only: {name!r}.")
    return name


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

    async def apply_index_changes(self, changes: list[IndexChange]) -> AppliedChanges:
        return await self.apply_each(changes, self._apply)

    async def _apply(self, change: IndexChange) -> None:
        index = change.index
        name = _safe(index.name or index.default_name())
        if change.action == "drop":
            await self.submit(DROP, indexName=name)
            return
        if index.kind not in (IndexKind.RANGE, IndexKind.UNIQUE):
            raise ValidationFailed(f"A {index.kind.value} index in JanusGraph needs a mixed index backend.")
        await self.submit(
            CREATE,
            indexName=name,
            indexLabel=_safe(index.label),
            indexKeys=[_safe(k) for k in index.keys],
            indexUnique=index.kind == IndexKind.UNIQUE,
        )
