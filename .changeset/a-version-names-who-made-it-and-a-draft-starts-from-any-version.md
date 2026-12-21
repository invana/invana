---
"invana": minor
---

A model's versions name who made and who published them, a draft can start from an older version, and deleting a type from a draft shows what goes with it.

Each version in `…/models/{model}/versions` now answers `created_by_name` (who started the draft, created
the model, imported it or drafted it from the data) and `published_by_name`, each the person's display
name, else their username. Versions made before this keep `created_by_name` empty. A migration adds the
column.

`POST …/models/{model}/draft?from=<n>` starts the draft as a copy of version `n` instead of the active one;
it still stages against the active version. A version that does not exist is refused with `not_found`.

`GET …/models/{model}/draft/node-types/{key}/delete-impact` lists what goes with a node type deleted from
the draft: the draft's edge types that join it, its key and rules, the Worlds that hide or filter on it,
and its records as the model's counts read them. Nothing changes.

`GET …/stitches/suggestions?model=<name>` keeps the suggestions with a side in that model, and a model
that has only a draft is now suggested from its draft's types.
