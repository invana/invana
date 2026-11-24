---
"invana": minor
---

Records can be fixed and added by hand. `invana records fix` writes the values given (`--set`, `--clear`) into records that exist, and `invana records add` adds one record; each prints its preview, asks, and writes a load that `invana loads undo` reverses. A fix refuses a record with a value changed since it was read, and a key no record holds; an add refuses a key already held. The API has the same as `POST …/models/{model}/types/{type}/records/fix` and `…/records/add`, each a draft previewed and run like any load, with an optional `note`.
