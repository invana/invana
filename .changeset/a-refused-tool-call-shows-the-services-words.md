---
"invana": patch
---

When a mail server or an MCP server refuses a tool call, you now see what it said: the mail server's own words for a folder that does not exist, and an MCP server's reason beside its status.

A failed call to a tool of an app, a mail server or a webhook is now recorded with the kind of failure and the names of its arguments, never the service's message, which can repeat a value it was sent. What the service said is shown to whoever makes the call.
