"""The JanusGraph connector: Gremlin, over JanusGraph Server.

Its package's manifest names it; the engine imports it on first use.
"""

from invana.backend.connectors.sources.graph.gremlin import GremlinConnector


class JanusGraphConnector(GremlinConnector):
    """JanusGraph, a distributed graph database, over Gremlin Server."""
