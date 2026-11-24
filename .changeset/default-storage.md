---
"invana": minor
---

Every deployment starts with storage: on its first start the engine connects to the RustFS store that Docker Compose bundles and picks it as storage, as an `s3` connection named `invana-storage`. To use AWS S3 or MinIO instead, set `INVANA_STORAGE_URL`, `INVANA_STORAGE_BUCKET`, `INVANA_STORAGE_ACCESS_KEY` and `INVANA_STORAGE_SECRET_KEY` before the first start. A production engine refuses the bundled store's default secret. An admin can later pick another store, or none, and a restart keeps that choice.
