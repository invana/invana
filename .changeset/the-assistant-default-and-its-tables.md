---
"invana": minor
---

The assistant's groundwork. The LLM default job **Answering questions** is now **Assistant** (`assistant` in the API; a stored `answer_questions` default is renamed on migrate). The database gains the assistant's sessions, turns, proposals and their steps, and two settings cap a turn: `INVANA_ASSISTANT_MAX_STEPS` (tool calls in one turn, 12 by default) and `INVANA_ASSISTANT_MAX_TOKENS` (the most each LLM step may write, 4,096 by default). Run `invana migrate` after upgrading.
