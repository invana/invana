---
"invana": minor
---

A World is now a boundary for every read of a Graph's data, not just for QueryPlans. The engine turns the World into a virtual subgraph that every query runs inside: TinkerPop's `SubgraphStrategy` on Gremlin databases, the same conditions on every node and relationship on Cypher ones. Nothing is copied. New World-scoped reads, `GET …/graphs/{graph}/nodes?type=&world=` and `…/nodes/{id}/neighbours?world=`, answer 404 for a node outside the World. The connection-level node and neighbour reads become an admin-only diagnostic.

Each World now picks, for every node and edge type it sees, which property its filters read: a point in time or a start–end period for the date window, latitude and longitude for a bounding box, and a region code. The same type can be filtered on different properties in different Worlds. The World modal offers each type's candidates with a suggested pick, the World card shows which property each type is filtered on and which types aren't filtered, and the draft check warns when a publish would remove a World's field (that World then refuses reads until the field is picked again). Properties no longer carry a time or geo role. Changes to Worlds and guardrails are recorded in the access record, and every query run records the scope it ran under.
