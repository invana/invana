---
"invana": minor
---

On a Model board, selecting an edge type opens its card: its name, the relationship type in the database, its two ends and its properties. Modellers and admins edit it into the draft, add or edit a property in the same modal as a node type's, or delete it from the draft; the first save starts a draft. Others read it. Connect inside one model now has **Check**, which says whether the data has that relationship between the two types, read from a sample; the edge type can be added either way. New route: `POST /api/graphs/{graph}/models/{model}/draft/edge-types/check`.
