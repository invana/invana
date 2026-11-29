---
"invana": minor
---

A draft now keeps every edit with who made it: each type or property added, changed or removed, each adopted index, and a model brought in from a file, a starter or the data as one import. An edit accepted from the assistant names its proposal, and an API key's edit names the key's owner. The edits stay with the version once it is published. `GET /api/graphs/{graph}/models/{model}/versions/{number}/changes` lists a version's edits, oldest first; a version's diff now also names each change's type key.
