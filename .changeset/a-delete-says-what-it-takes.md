---
"invana": minor
---

Deleting a Graph, a model, a World or a connection answers first what it would take and what blocks it (`…/delete-impact`), and refuses with `delete_blocked` (409) while anything still uses it: a model while a World sees it, a World while a board reads it, a connection while a Graph or an LLM default uses it. A Graph takes everything in it; the database's own data stays.
