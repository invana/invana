"""The Memgraph connector: portable Cypher over Bolt.

Memgraph has no ``elementId()``: a node's id is its integer ``id()``, which the
driver returns as a string, so a node is found by that instead.

Its package's manifest names it; the engine imports it on first use.
"""

from invana.backend.connectors.sources.graph.cypher import CypherConnector


class MemgraphConnector(CypherConnector):
    """Memgraph, the in-memory graph database, over Bolt."""

    node_by_id = "id(n) = toInteger($id)"
