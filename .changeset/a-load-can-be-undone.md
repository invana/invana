---
"invana": minor
---

A load can be undone: the undo removes the records the load created, with their edges, and puts back the values it changed, along with the provenance stamp they had. Anything changed since the load, by a later load or outside Invana, is kept and counted, never overwritten. The undo is a load of its own, logged and previewable before it runs; a load is undone once, and a failed undo can be run again.
