---
"invana": patch
---

Activity lists your sign-ins, changes and tool calls in one list.

`GET /api/access/events` returns the caller's own events, `tool_called` included, in the same
`{events, total, until}` answer as `/api/access/audit`, newest first, with the same `action`,
`outcome`, `until`, `offset` and `limit`. `/api/access/audit` still leaves tool calls out. Both
read the caller's events only, never another user's.
