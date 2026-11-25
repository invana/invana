---
"invana": minor
---

A model imports from an OWL or RDFS ontology, schema.org included, in Turtle, N-Triples, JSON-LD or RDF/XML: `POST …/models/import` with `format: owl` and the `types` to bring, which pull in their parents and the classes their properties point at. Classes become node types, `rdfs:subClassOf` becomes `extends`, datatype properties become properties, object properties become edge types and `owl:hasKey` sets the key; restrictions, equivalences and individuals are listed as skipped. A dry run answers the draft and the report. A version exports as OWL or SHACL (`?format=owl|shacl&syntax=turtle|json-ld|rdf-xml`). The engine never fetches: a JSON-LD file naming a remote `@context` anywhere in it is refused.
