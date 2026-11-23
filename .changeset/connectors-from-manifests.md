---
"invana": patch
---

Settings › Connections lists only your connections, each with its connector's mark, whether it was reachable when last checked, and its address. **New connection** opens a catalog of the installed connectors as cards; picking one opens its form, with no kind to choose. A failed Test still lets you **Save anyway**, since a database can be down while it is set up. A connection's page shows its version and last check, with Check, Edit and Delete under ⋯.

Each connector package now describes itself in a `manifest.yaml` (title, summary, category, protocol, publisher, icon, docs link, address field, capabilities and its connector class), and registers its package rather than its class. `GET /api/connectors` reads only the manifests, so listing loads no database driver, and says how many connections each has; `GET /api/connectors/{kind}` adds the settings schema. Every check of a saved connection is stored on it (`last_check` on `GET /api/connections`).
