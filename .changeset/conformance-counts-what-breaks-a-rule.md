---
"invana": minor
---

Health › Conformance counts the nodes whose values break the active versions' rules (required, min and max, values, unique), per type and rule, checked after each publish and load and on **Check again**. Each rule opens its type's records, the tree sorts types into Breaking nodes and In step, and Health › Overview's tile and 90-day trend now read the counts. `GET · POST /api/graphs/{graph}/conformance` answers them, and a Graph carries its total.
