---
"invana": patch
---

A Graph says how many changes are staged across its open drafts, so the board's changes badge counts changes, not drafts.

`GET /api/graphs/{graph}` gains `staged`: each open draft's staged changes, summed by the engine. The Global model's ± badge on the board's rail reads it; with no draft open it is 0 and the badge is not drawn.
