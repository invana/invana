---
"invana": minor
---

Node types, edge types and properties carry a status (proposed · approved · deprecated) and tags, edited through the draft like any other change: **Status** and **Tags** in a type's header and on an edge type's card, both in the property modal, and Status and Tags columns in the properties table. A guardrail can target `tag:pii`, which reaches every property carrying the tag, or whose type (or a parent of it) does, whatever the property is called; the guardrail modal offers the tags in use and says why each property matches. A deprecated type or property is warned of, never refused: Explore marks a panel that reads one and Read from lists it, the assistant is told not to use it, Records and the type's page say so, and a load into one keeps a warning. LinkML carries status and tags as `invana_status` and `invana_tags`; OWL writes and reads `owl:deprecated`. New: `GET /api/graphs/{graph}/tags`; a guardrail's `matches` now lists `{property, reason}`.
