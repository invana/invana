---
"invana": minor
---

The engine counts what Loads, a load, Upload and Merge show.

- `GET …/loads/summary` adds `by_state`, its loads per state, and `last` is now the newest load (`id`, `how`,
  `source`, `by`, `at`) rather than a time; Loads says *by n loads; n undone, n running* and the last load's file
  and who ran it.
- A load and a preview add `columns_mapped`, the source's columns the mapping reads (*Columns 10 of 11*), and
  `refused_by`, the refused rows per reason and property, which replaces `refused_by_code`; a load and Upload say
  each reason in words (*runways is not a whole number · 9 rows*).
- A merge's preview adds `edges`: per edge type and direction, the type at the far end, the edges moved and those
  dropped, as duplicates or self-loops; Merge shows them by type with why each was dropped.
