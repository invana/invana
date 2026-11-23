---
"invana": patch
---

Settings opens as one modal over the page you are on, with its sections in a searchable list on the left:
**Appearance**, **Connections** and, for admins, **Access record**. Where you are in it is part of the URL
(`?settings=access`, `?settings=connections/<id>`), so a link reopens it there and Back steps through it. A
connection's details now open inside the modal; the `/access` and `/connections/<id>` pages are gone.

The access record pages from the engine instead of loading everything: `GET /api/access/events` takes `offset`,
`limit` and `until` (which keeps later pages still while new events arrive), filters by several actions, outcome and
part of a username, and returns the `total`. Studio shows it as a paged table with Action and Outcome filters and a
search by user.
