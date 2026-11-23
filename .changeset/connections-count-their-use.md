---
"invana": minor
---

The engine now counts how each connection is used and keeps what it holds. Every call through the guard, from a route or a feature, is recorded as **Tool called** with its connection, tool, World, duration and outcome; a refused call is recorded the same way, with why, and is no longer also an **Access denied**. **Data read** is gone: those reads are tool calls now. Each call is also rolled up by day, so a connection's use is read from a few rows.

New endpoints: `GET /api/connections/{id}/stats` reads what a connection holds (a graph's nodes, relationships, labels, relationship types, labels in a published model, indexes and constraints; a tool connection's tools, how many are switched on, write and destructive) and stores it, so `GET /api/connections` now carries each connection's last `stats` without contacting any source; a successful check refreshes it. `GET /api/connections/{id}/usage` (admins) gives calls, refused, failed, p50 and p95, calls a day, and the top tools, people and Worlds, with the latest refusals. `GET /api/connections/usage` (admins) gives the same at a glance for every connection. `GET /api/connections/{id}/board?tab=overview|usage` returns the connection's Overview or Usage board, ready to draw. Access record events now carry `connection_id`, `tool`, `world_id`, `duration_ms`, `ok`, `tokens_in` and `tokens_out`.
