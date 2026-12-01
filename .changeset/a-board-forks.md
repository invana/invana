---
"invana": minor
---

A board forks: a new board and a conversation that carries on from the board's, with nothing copied.

- **Fork** in the board's new ⋯ menu, beside **Delete board**, which moved there, makes a board with the
  same spec (titled `… · fork`) and opens it. The fork's conversation reads its parent's turns up to the
  latest settled one, then its own; the LLM is given the same history. A board with no conversation forks
  as a board alone.
- **The thread shows where it forked.** A line across the panel reads `Forked after turn N from <board>`,
  its board a link back; turns cleared with the parent's conversation are left out and counted in a line
  of their own.
- **Nothing is duplicated.** `assistant_sessions` gains `forked_from` and `forked_at_turn`; the inherited
  turns stay the parent's and are counted once. Each turn in
  `GET …/assistant/sessions/{id}` names its `session_id`, and a fork's provenance lists the inherited turns
  as the parent's.
- **A parent is never removed.** Delete conversation and the keep-days sweep clear the text of a session a
  fork reads from, never the session; clearing it clears the fork's inherited turns too, and the fork keeps
  its own.
- `POST /api/graphs/{graph}/boards/{board}/fork` → the new board.
