"""A version as SHACL shapes: what its rules hold the data to.

One ``sh:NodeShape`` per concrete node type, targeting its class (the same IRIs
the OWL export writes). A shape holds the type's effective properties, inherited
ones included, since ``sh:targetClass`` does not follow subclasses without
inference; and an ``sh:property`` per edge type leaving it or an ancestor::

    graph = to_shacl("AirRoutes", "Airports and routes", content)

=========================  ===========================================
version                    shape
=========================  ===========================================
``key``                    ``sh:minCount 1`` · ``sh:maxCount 1``
``required``               ``sh:minCount 1``
not ``multivalued``        ``sh:maxCount 1``
``enum`` · ``values``      ``sh:in``
``constraint`` min · max   ``sh:minInclusive`` · ``sh:maxInclusive``
an edge type               ``sh:path`` the edge, ``sh:class`` the target
=========================  ===========================================
"""

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, SH

from invana.backend.ontology.exchange.owl import TO_XSD, class_iris, model_iri, property_iri
from invana.backend.ontology.models.base import Content, Property, Range
from invana.backend.ontology.models.hierarchy import ancestors, flatten


def _allowed(p: Property) -> list[str]:
    if p.constraint and p.constraint.values:
        return p.constraint.values
    return p.values if p.range is Range.ENUM else []


def _property(graph: Graph, shape: URIRef, name: str, p: Property) -> None:
    node = BNode()
    graph.add((shape, SH.property, node))
    graph.add((node, SH.path, property_iri(name, p)))
    graph.add((node, SH.datatype, TO_XSD[p.range]))
    if p.key or p.required:
        graph.add((node, SH.minCount, Literal(1)))
    if p.key or not p.multivalued:
        graph.add((node, SH.maxCount, Literal(1)))
    allowed = _allowed(p)
    if allowed:
        graph.add((node, SH["in"], Collection(graph, BNode(), [Literal(v) for v in allowed]).uri))
    if p.constraint is not None:
        for bound, predicate in ((p.constraint.min, SH.minInclusive), (p.constraint.max, SH.maxInclusive)):
            if bound is not None:
                graph.add((node, predicate, Literal(bound)))


def to_shacl(name: str, description: str, content: Content) -> Graph:
    """``content``'s concrete node types as SHACL node shapes."""
    graph = Graph()
    ns = Namespace(f"{model_iri(name)}#")
    graph.bind("sh", SH)
    graph.bind(name.lower(), ns)
    classes = class_iris(name, content)
    for t in flatten(content).node_types:
        if t.abstract:
            continue
        shape = ns[f"{t.name}Shape"]
        graph.add((shape, RDF.type, SH.NodeShape))
        graph.add((shape, SH.targetClass, classes[t.key]))
        for p in t.properties:
            _property(graph, shape, name, p)
        lineage = {t.key, *(a.key for a in ancestors(content, t))}
        for e in content.edge_types:
            if e.source_key in lineage and e.target_key in classes:
                node = BNode()
                graph.add((shape, SH.property, node))
                graph.add((node, SH.path, URIRef(e.iri) if e.iri else ns[e.name]))
                graph.add((node, SH["class"], classes[e.target_key]))
    return graph
