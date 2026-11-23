"""The TinkerGraph connector: Apache TinkerPop's in-memory graph behind a Gremlin Server.

Its package's manifest names it; the engine imports it on first use. TinkerGraph needs
nothing beyond the Gremlin protocol base.
"""

from invana.backend.connectors.sources.graph.gremlin import GremlinConnector


class TinkerGraphConnector(GremlinConnector):
    """TinkerGraph, over a Gremlin Server's WebSocket."""
