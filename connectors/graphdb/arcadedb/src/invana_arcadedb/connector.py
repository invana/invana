"""The ArcadeDB connector: Gremlin, through ArcadeDB's Gremlin Server plugin.

Its package's manifest names it; the engine imports it on first use.
"""

from invana.backend.connectors.sources.graph.gremlin import GremlinConnector


class ArcadeDBConnector(GremlinConnector):
    """ArcadeDB, a multi-model database, through its Gremlin Server plugin."""
