---
"invana": minor
---

Assistant conversations are kept for as long as you choose.

Each person has a `keep_days` setting, 90 days by default, and a conversation is deleted that many days after its last
turn, with its turns and proposals. `-1` keeps them for ever; anything else is at least 7. A conversation with a turn
running or a step still waiting for a decision is left alone, and steps you accepted stay in the access record.
It is one of the person's assistant preferences (`GET` and `PUT /api/assistant/preferences`), with the install
default in `INVANA_ASSISTANT_KEEP_DAYS`. The engine sweeps once at start and then every day.
