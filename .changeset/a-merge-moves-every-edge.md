---
"invana": patch
---

Where a database holds several edges of one type between two records, merging one of them moves each, but those equal in
every value to one the survivor has, and undoing the merge brings each back. An undo touches only the edges its load
made. A row of an edge load whose two records are joined by several edges already is refused (`edge.several`), as
nothing says which it is; before, it was written to all of them.
