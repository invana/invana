---
"invana": patch
---

Memgraph, ArcadeDB and JanusGraph connect like Neo4j and TinkerGraph: each is its own package (`invana-memgraph`, `invana-arcadedb`, `invana-janusgraph`) with a manifest, so they appear in the connector catalog, and each shows its schema, sample nodes and neighbours. Connector packages now live in plain-named folders (`connectors/graphdb/neo4j/`); their pip names keep the `invana-` prefix.
