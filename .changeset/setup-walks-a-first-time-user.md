---
"invana": minor
---

Setup walks a first-time user from nothing to a first answer.

| Change | Detail |
|---|---|
| `GET /api/me/setup` · `GET /api/graphs/{graph}/setup` | the four steps (connect, model, publish, board), each done or not and when, read from what exists; `/api/me/setup` reads the caller's Graph and answers all-undone with none |
| Studio · Home | the Setup card reads "Get started · n of 4": done steps are checked with their date, the next one is lit with its reason and one button (New Graph, Draft from the data, Open the model, Open Explore); someone who may not do it is told whom to ask |
| Studio · header | a "Setup n of 4" button opens the same steps from any page; card and button go away at 4 of 4 |
