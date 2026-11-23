---
"invana": patch
---

Invana connects to graph databases. Admins add a Neo4j or TinkerGraph connection in **Settings › Connections**, test it
before saving, and its password is stored encrypted (`INVANA_ENCRYPTION_KEY`) and never shown again. Anyone signed in
opens a connection to see its node labels and relationship types with counts and property keys, and a sample of any
label. Each database is its own package (`invana-neo4j`, `invana-tinkergraph`) on shared Cypher and Gremlin bases, and
every connection change and read is in the access record.
