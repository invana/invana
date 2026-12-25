---
"invana": minor
---

The storage every user starts with, `invana-storage`, now belongs to the install. It opens with the engine's own
`INVANA_STORAGE_*` settings, in a folder of its user's own, and keeps no copy of them, so a changed key or address
takes effect at the next restart. Its settings can no longer be edited; it can still be renamed, switched or deleted, and
an S3 connection of your own can be picked instead. Run `invana migrate`, then restart the engine: it takes over the ones
made before, and logs any that was set to another bucket or prefix, whose files stay where they are.
