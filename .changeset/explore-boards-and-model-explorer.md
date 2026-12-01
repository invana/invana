---
"invana": minor
---

Explore's left nav has two views: the **Boards explorer** and the **Model explorer**.

- **Boards explorer** lists your boards under **Recent** · **All** · **With story** tabs, with **Find a board**
  and **New board**, as Home's Your Graphs. A board with a story is marked ▶; With story opens it playing.
- **Model explorer** lists each model's node types, then its edge types (`route  airport → airport`), each
  counted in the World. Clicking an edge type draws a new board of up to 25 of its edges with their end nodes.
- The view you pick stays picked while you open, draw or close boards.
- `GET /api/graphs/{graph}/edges/counts?world=` → each edge type's edge count in the World, its ends by node
  type name. `GET …/boards` answers each board's `has_story` and your last `read_at`.
