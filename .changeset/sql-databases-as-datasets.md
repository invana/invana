---
"invana": minor
---

PostgreSQL and TimescaleDB can be connected, from the new `invana-postgres` package: two connector kinds, `postgres` and `timescaledb`, under a new **SQL databases** category. Their tables and views, and TimescaleDB's hypertables, are read as datasets: each with its kind, estimated count and fields. Every session is read-only with a 10-second statement timeout, and a dataset's name is matched against what the database holds before it is read, never put into SQL as given.

New endpoints: `GET /api/connections/{id}/datasets` and `GET /api/connections/{id}/rows?dataset=&limit=`. Two new tools, **List datasets** and **Read rows**, start on for every role. A SQL connection's Overview shows how many datasets it holds, their rows and the database's size; its Usage counts reads **By dataset**, and the access record now carries the `dataset` each read touched. In Studio a SQL connection has a **Datasets** tab: pick a dataset to see its first rows.
