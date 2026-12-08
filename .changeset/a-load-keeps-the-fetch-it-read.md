---
"invana": minor
---

A load records exactly what it reads. A load from a connection notes the dataset's version as `read_as` (for Web pages, the fetch: `competitors@<fetch>/company`) and runs on that version, so a newer fetch never changes what it reads. A proposed load whose fetch moved on is now stale even when the new fetch has the same columns and row count. Web pages keep every fetch a load read, beyond the last 10, for as long as the load is kept. For connector authors, `invana.testing` holds the engine's test fixtures (a test database and the app with every installed package), so a package tests its routes against the real engine.
