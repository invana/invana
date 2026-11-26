---
"invana": minor
---

A Graph is held by a graph database; modellers create them.

| Change | Detail |
|---|---|
| `category` on a connection | `GET /api/connections` returns each connection's connector `category`; `?category=` and `?free=true` narrow the list to a kind of source and to connections no Graph is over |
| `POST /api/graphs` | refuses a connection whose connector is not a graph database: 422 `graph.not_graph_database`; open to modellers as well as admins. Renaming and deleting a Graph, and adding a connection, stay admin-only |
| Studio · New Graph | lists free graph databases only; with none an admin's **Add a database** opens Settings › Add a connection filtered to graph databases and returns with the new connection chosen and the typed name kept, a modeller sees it disabled ("Ask an admin to add a database"), an analyst sees New Graph disabled with its reason |
| Studio · Home | on first login **Connect a database** opens that filtered flow and **Import a model** reads "Create a Graph first" until a Graph exists |
