---
"invana": minor
---

Govern now has a History view: the Graph's governance events, newest first and grouped by day, with when, who (the person, an API key or the assistant), what, and a link to it; a year of events as an activity grid; Action and Model filters in the tree; and **Export CSV** with the same filters. A type's page has a History tab with every edit to it across the model's versions, and the publish modal lists each change with who made it. `GET /api/graphs/{graph}/history` pages the events like the access record, `…/history.csv` exports them, and `GET …/models/{model}/types/{key}/history` lists a type's edits.
