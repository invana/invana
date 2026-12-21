---
"invana": minor
---

A model drafted from the data keeps what drafting read and chose, and Studio shows it as a page.

- New model › From the data opens **Drafted from the data**: the labels and relationship types read, the nodes
  counted and the sample size; the node types (properties, key or *no key*) and edge types made; and every choice as
  In the data · Became · Why · State, those a person should decide marked *needs a look* (a possible enum, no key).
- While the draft is open: **Discard draft** (a model never published is deleted), **Open the draft** and **Review
  and publish v1**.
- `POST …/models/draft-from-data` answers the model and its `drafted` record in place of `reasons`; the record is
  kept on v1 (`ontology_model_versions.drafted`, a new migration) and served by `GET …/models/{model}/drafted`.
