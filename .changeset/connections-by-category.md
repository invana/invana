---
"invana": minor
---

Settings › Connections is rebuilt. The list groups every connection by category and, for admins, opens with tiles for the last 30 days (connections, calls, refused, failed); each row shows its state, its connector, what it holds, and for admins its calls with a sparkline, refused, failed, p95, who used it most and when it was last used. **Add a connection** lists every installed connector under its category, each card with who publishes it and when it last changed. A connection opens to one page with tabs: **Overview** (the last check, what it holds and its use, and the Graphs over it), **Schema**, **Sample** and **Indexes** for graphs, **Tools**, **Usage** (calls a day, by tool, by person and by World, and the latest refusals) and **Settings**, where a connection is changed or deleted. Every tab has its own link. The connection form's Test button is now **Check**.

Connector manifests now say when a connector last changed (`released`), and `GET /api/connectors` returns it. New endpoint: `GET /api/connections/{id}/indexes` (admins). `GET /api/connections/usage` now returns the totals with the per-connection rows.
