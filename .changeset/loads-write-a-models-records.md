---
"invana": minor
---

The engine loads rows into a model: a CSV, JSON or JSON Lines file kept in storage, or a dataset of a connection, written into one node or edge type. Every row is checked against the model's active version and matched to a record by its key; only values that changed are written, each stamped with `_inv_*` provenance and logged with the value it replaced, so running the same load again writes nothing. Two new settings: `INVANA_LOAD_BATCH` (rows per transaction, 1,000) and `INVANA_LOAD_MAX_BYTES` (largest upload, 500 MB). A load left running when the engine stops is marked failed (`interrupted`) on the next start. Points on Neo4j and Memgraph now read back as `{"lat", "lon"}`.
