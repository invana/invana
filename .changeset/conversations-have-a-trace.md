---
"invana": minor
---

Settings › Conversations shows your assistant conversations as a trace.

The list covers every Graph you have used, with the engine's counts of turns, calls, failed calls, tokens and time.
A row opens into a timeline on the conversation's own clock that keeps four kinds of time apart: the LLM thinking,
each tool call, how long you took to decide on a proposed step, and idle time between turns. A call opens in the
right sheet with what went in, the policy, what came back and what the LLM saw. Only you can read your conversations.

Each tool call records when it started (`started_ms`) and each turn records its LLM rounds, so conversations
before this change show their calls without the thinking. `GET /api/assistant/sessions` lists your conversations
across Graphs with filters and paging.
