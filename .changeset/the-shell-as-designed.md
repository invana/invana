---
"invana": minor
---

The Studio shell now matches its design. The header has **Open anything** (⌘K), which opens a view, a model, a node type, a Graph or a Settings section by name. Next to it are the loads running on the open Graph, the Assistant (shown, but disabled until the assistant arrives) and a round account button. The views column ends with Agents and Access (marked Later), Settings and your account. Its icons stay in place whether the column is open or folded, and when folded, Models and Database show a dot while a draft is open or drift is found. Inside a Graph, a status bar at the foot shows the Graph and its database, how many models, node types, edge types and stitches it has, the drafts open, the loads running and the theme. `GET /api/graphs/{graph}` now also returns `edge_types`, `stitches` and `drafts`.
