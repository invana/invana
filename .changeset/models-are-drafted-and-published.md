---
"invana": patch
---

A Graph names a connection and holds versioned models. In Studio's Model product you start a model blank, from the AirRoutes starter or from a LinkML file; edit its node types, edge types and properties in a draft; review what changes and publish it. Publishing creates the declared indexes and uniqueness constraints on Neo4j, Memgraph, JanusGraph and ArcadeDB (TinkerGraph keeps them declared). The global model draws every model's active version at three levels of detail, every version keeps its diff, and a version exports as LinkML.
