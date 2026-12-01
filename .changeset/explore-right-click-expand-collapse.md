---
"invana": minor
---

A board's canvas grows and shrinks from a right-click.

- **A node:** **Expand** (25 neighbours, both ways), **Expand out →**, **Expand in ←**, **Expand along ▸** (one row
  per edge type and direction, counted in the World, a stitch marked) and **Collapse**, which takes off what that
  node's expands added and keeps a node still linked to another one on the board.
- **An edge:** expand along its type from both ends or from one. **A selection:** Expand all, out, in, Collapse all.
- After each step the canvas says what changed, with **More 25** while there is more, and **Undo**. Nothing is saved.
