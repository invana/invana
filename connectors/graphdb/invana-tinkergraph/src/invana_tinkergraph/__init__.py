"""The TinkerGraph connector: Apache TinkerPop's in-memory graph behind a Gremlin Server.

Installed, it registers as the ``tinkergraph`` connector kind. TinkerGraph needs
nothing beyond the Gremlin protocol base.
"""

from invana.backend.connectors.sources.graph.gremlin import GremlinConnector


class TinkerGraphConnector(GremlinConnector):
    """TinkerGraph, over a Gremlin Server's WebSocket."""

    kind = "tinkergraph"
    title = "TinkerGraph"


__all__ = ["TinkerGraphConnector"]
