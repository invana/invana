"invana": patch
---

Each done Setup step says what made it done, and a Graph's suggestions end with Upload data and New Graph.

`GET /api/graphs/{graph}/setup` and `/api/me/setup` steps now carry a `detail` line: the connection and the nodes
read, the model, its version and the types, the version published, or the first board's title; null when there is
nothing to say. `GET /api/me/search` adds `upload_data` once a Graph has a published model and no load, and `new_graph`
last, which has no place.
