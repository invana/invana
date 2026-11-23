---
"invana": minor
---

A Graph can be queried with a QueryPlan: a start type, up to three steps along edge types or stitches (relationship stitches by name, anchors as `anchor`), and a limit. The engine checks the plan against the active versions, its World and the guardrails, says exactly what is wrong when it cannot run (`plan.unknown_type`, `plan.out_of_world`, `plan.guarded`, …), and compiles it to Cypher or a Gremlin traversal with every value kept a parameter. The same plan returns the same nodes and edges, named by their model types, on Neo4j, Memgraph, TinkerGraph, JanusGraph and ArcadeDB. Every run is recorded by its shape and timing, never its values. New endpoints: `POST …/query`, `…/query/validate`, `…/query/explain` and `GET …/query-runs`.

Guardrails say what may never leave a Graph (never returned, never filtered on) or leaves it masked (returned as •••). They are in force in every World, and Studio's new Guardrails page lists them with how many properties each matches. A World can now also set a date window and regions, which filter every type with a time or geo property.
