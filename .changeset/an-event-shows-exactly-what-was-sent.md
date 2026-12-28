---
"invana": minor
---

Access › Activity › Events shows what each step sent more exactly. A call to an MCP server's tool lists the fields it carried, through a stand-in or as a value the conversation was sent, each with its level, and opens with the values as they left; an LLM call opens with the tools sent with it; a refused step says that nothing was sent, and one waiting for approval that nothing was sent yet. A call approved after its tool was switched off in Settings, or is no longer offered, is now a refused step, and so is an LLM call that the connection's switches stop. A tool call that fails before it leaves shows nothing as sent. The Field filter offers every field the period's steps carried, not the ten sent most, and the period goes past 30 days: 90 days, 1 year or All time. `GET /api/activity/events/fields` lists those fields.
