---
"invana": minor
"studio": minor
---

A model's owner can drop one index or constraint by its database name, on one of the model's labels: `POST /api/graphs/{graph}/models/{model}/drop` with `{name}`. Like repair, it goes through the schema seam, so Invana itself refuses it and an extension that manages the schema does it; a read-only connection is never written through. Each drop is recorded as `index_dropped` in the access record and shows in the Graph's History and the Audit table.
