---
"invana": minor
---

A Graph now keeps its days, kept for ever: each query run, settled load, governance event and drift check adds to the day's activity of the Graph and of the model it touched, in the same transaction as the fact. `GET /api/graphs/{graph}/activity?days=&model=` answers every day of the window, oldest first, with its queries, refusals, failures, p95, loads, records written, rows refused, events and drift; a day with nothing reads as zeros. Upgrading fills past days from the query runs still kept, every settled load and every governance event.
