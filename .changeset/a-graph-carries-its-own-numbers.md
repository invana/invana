---
"invana": patch
---

A Graph names its connector and the last check, how many policies cover it and what its database held.

`GET · POST · PATCH /api/graphs` now return `policies`, `connector_title`, `last_check`, and
`database_nodes` · `database_edges` · `database_read_at`, each null until there is something to say (the
database figures until its connection's figures were read). `GET /api/graphs/{graph}/delete-impact` adds
`database: {nodes, edges, read_at}`, so the confirm can say the database's own data stays.
