---
"invana": patch
---

The Graph's usage reads its own number of runs and its slow shapes, not a sum of its models.

`GET /api/graphs/{graph}/usage` now carries `runs` (the Graph's `ok` runs in the window, each once, even when
a run touched several models or none) and `slow` (the distinct query shapes across the Graph whose p95 over
`ok` and `failed` runs is over 500 ms). Models come most-used first, and a model with no runs reads 0.
