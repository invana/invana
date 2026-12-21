---
"invana": patch
---

The global model lists a removed stitch with the end that went, and every stitch carries how many it crosses.

A stitch removed by a publish stays in the global model with `gone` set to `from` or `to`. A relationship
stitch now stores `crossings` (its edges of its type between the two labels) with `counted_at`, counted in
the database when it is declared and again after every publish; both are null until counted, and a database
that does not answer leaves the last count. A migration adds the two
columns.
