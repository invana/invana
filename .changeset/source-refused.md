---
"invana": patch
---

When a connected database answers with an error (a query it cannot run, credentials it no longer accepts), Invana now says so — "Memgraph refused the request: …", code `source_refused` — instead of reporting that it did not answer. Studio shows the database's own reason for both cases rather than a generic "Something went wrong".
