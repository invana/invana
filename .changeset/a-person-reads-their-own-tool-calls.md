---
"invana": minor
---

A person reads their own tool calls.

Settings › Tool calls lists the calls a person made to their connections' tools, and those the assistant
made for them, 12 to a page with the engine doing every filter (When, Kind, Connection, Outcome, Duration,
search by tool). A row opens in the right sheet on the kit's call card; **Open the run** goes to the
conversation, turn and step the call came from. A connection's Usage tab has **View calls**.

`GET /api/access/tool-calls` and `GET /api/access/tool-calls/{id}` return only the caller's own calls.
The call record now keeps a failed or refused call's error, what refused it and the conversation, turn and
step it was made in. Usage and the Connections list count the caller's own calls.

`access_events` older than `INVANA_ACCESS_EVENTS_KEEP_DAYS` (365 by default, 30 at least, -1 for ever) are
deleted daily; the daily usage figures are kept. Whoever runs the install and needs the record for longer exports it
to an observability stack first.
