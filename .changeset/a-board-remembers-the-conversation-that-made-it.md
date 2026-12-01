---
"invana": minor
---

A board remembers the conversation that made it, and says so on `GET /api/graphs/{graph}/boards/{board}/provenance`.

A board the assistant creates takes the session as its conversation, and a board drawn by hand takes the session of its
first question. The provenance answers the question, the conversation's LLM, the tools that ran, and each time the
board was read, by whom, in which World.

Deleting a board's conversation, and the keep-days sweep, clear its text and keep the session and its tool names; a
conversation with no board is removed as before. Reading a board writes a `board_read` access event.
