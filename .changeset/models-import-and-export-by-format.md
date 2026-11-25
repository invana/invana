---
"invana": minor
---

Models import and export by format. `POST …/models/import` takes `{format, content, name?, dry_run?}` and answers the model it created with the draft and an import report; a dry run creates nothing. `GET …/models/{model}/export?format=linkml` replaces `…/linkml`. Node types, edge types and properties keep the `iri` of the ontology class or property they came from, written to LinkML as `class_uri` and `slot_uri`. LinkML is the first format; OWL and SHACL follow.
