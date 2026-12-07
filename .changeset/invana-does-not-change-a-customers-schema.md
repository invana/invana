---
"invana": minor
"studio": minor
---

Invana never writes a customer's database schema. Publishing a model creates no index or uniqueness constraint, drift lists no index findings, and `drop_undeclared` is removed from publish. Creating, repairing, adopting and dropping indexes and constraints is an enterprise feature: the connectors lose their index-writing code and the `change_indexes` tool, and `Services` gains a `schema` seam that an extension replaces (Invana's own manages nothing). Reading indexes stays. Studio's Publish dialog no longer lists database changes, a property no longer has an Index choice, the Database page no longer offers Repair or Adopt, and Performance no longer shows advice or Add index; the keys, `unique` and `required` stay as model rules. Studio exports five schema slots as `web/schema` (`SchemaSlotsProvider`) where an app that composes it can draw all of that again; Invana's own app provides none.

A connection can be created read only: `read_only: true` on `POST /api/connections` starts every tool that creates, updates or deletes switched off, so Invana writes no data or schema through it. A new graph database connection in Studio has a Read only switch, and a connection returns `read_only`.
