---
"invana": patch
---

Publishing a model checks the data first. A uniqueness constraint over values that already repeat refuses the publish before anything in the database changes, naming how many values repeat and on how many nodes. A required, min, max or allowed-values rule that is new or changed shows how many nodes break it, as a warning; the database does not enforce these, so publishing goes ahead. Every graph connector counts repeats and rule breaks exactly, inside the database.
