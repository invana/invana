---
"invana": minor
---

A board forks from any turn of its conversation, and the assistant panel forks too.

- **Fork from here** under each settled answer in a board's conversation forks at that turn: the new board is
  the board **as it stood after that turn**, and its conversation reads the turns up to it. **Fork** in the
  panel's header forks from the last turn, as the board's ⋯ **Fork** does.
- **`board_versions`** keeps a board's spec each time it changes (create, patch, remove a panel, fork); a
  change that changes nothing writes no row. Each existing board starts with one version, its spec now.
- `POST /api/graphs/{graph}/boards/{board}/fork` takes `{turn}`: any settled turn the conversation reads, its own
  or inherited; left out, the last. A turn it does not read, or one still running, is `422 board.fork_turn`.
