---
"invana": minor
---

A query run now keeps what answered it: the model versions it read and its World's scope (the World, each model's version, hidden types, fields, window, box, regions and the guardrails in force), kept once per scope while a run names it. `GET /api/graphs/{graph}/runs/{id}` answers a run with those versions (who published each, when and why) and the scope, so a panel can say what it was read from even after a later publish or a World change.
