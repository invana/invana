---
"invana": minor
---

A World takes **conditions**: per node or edge type, a tree of All and Any groups of filters (at most 3 levels and
20 filters a type). It may also be a **neighbourhood**: a seed and every node within 1 to 5 hops of it one way, or 1
to 2 both ways, over the edge types it names. The members are found once per read, at most 5,000 (`world.too_large`
beyond). A plan's step takes `edge_where`, filters on the edge it crosses, and typed Cypher reads a relationship's
inline map and its `WHERE` comparisons into it. A publish warns when it drops a property a World's condition or seed
reads. `POST …/worlds/preview` counts what a drafted World would hold (records per type, a neighbourhood's
seeds and members, or that it is too large) and saves nothing.
