---
"invana": minor
---

A board can be renamed, and its kept versions stay few.

- **Rename** in the board's ⋯ menu opens a modal with the board's title; `PATCH /api/graphs/{graph}/boards/{board}`
  takes `{title}` and answers the board. A blank title is refused.
- **The daily sweep prunes `board_versions`** to the ones a fork can take: per board, the last version between two
  turns of its conversation; a board with no conversation keeps its newest. A fork at any turn still takes the
  board as it stood after it.
