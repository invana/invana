---
"invana": patch
---

An anchor stitch carries how many nodes it joins.

An anchor stitch now stores `crossings` with `counted_at`, like a relationship stitch: the from side's nodes whose
`from_property` value some to-side node holds as `to_property` — exact, or text compared case-insensitively when the
anchor's `match` says so. It is counted in the database, every node read, when the stitch is declared and again on
every recount; a node without the property never matches, and a database that does not answer leaves the last count.
Every graph connector answers `count_anchor_matches` (under *Read records*): Neo4j and Memgraph, ArcadeDB, JanusGraph
and TinkerGraph.
