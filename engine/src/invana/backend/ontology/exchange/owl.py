"""OWL and RDFS, schema.org included: an ontology read into a model draft, and a version written as one.

Reading maps what a property graph can hold and lists the rest in the report:

=======================================  ================================================
ontology                                 draft
=======================================  ================================================
``owl:Class`` · ``rdfs:Class``           node type; its IRI is the type's ``iri``
``rdfs:subClassOf`` a class              ``extends``; a second parent is noted, not mapped
a property whose range is a datatype     a property on its domain types
a property whose range is a class        an edge type per domain and range pair
``owl:hasKey``                           ``key`` on its first property
``owl:deprecated true``                  ``status`` ``deprecated`` on what it marks
restrictions, equivalence, individuals   skipped, and listed
=======================================  ================================================

Picked types bring their ancestors, so they keep what they inherit, and the
class ranges of their own properties one level deep, so their edge types have
both ends. No pick reads every class (up to ``MAX_TYPES``); an empty pick reads
none and only lists them in the report, for a picker. Everything is read in IRI
order: the same file and the same pick make the same draft. Writing gives an
``owl:Ontology`` of classes, datatype and object properties, ``rdfs:subClassOf``,
``owl:hasKey`` and ``owl:deprecated`` (a property shared by several types only when
all are deprecated); tags are not written, and the header comment names them::

    draft, report = from_owl(read_rdf(text), types=["Airline"])
    graph = to_owl("Aviation", "Airlines from schema.org", content)
"""

from collections import defaultdict
from collections.abc import Iterable

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, XSD
from rdflib.term import Node

from invana.backend.core.errors import ValidationFailed
from invana.backend.ontology.exchange.rdf import identifier, is_iri, local_name
from invana.backend.ontology.exchange.report import ImportReport
from invana.backend.ontology.models.base import Content, Property, Range, Status
from invana.backend.ontology.models.store import EdgeTypeIn, ModelDraft, NodeTypeIn

#: The most classes an import takes without a pick.
MAX_TYPES = 500

SCHEMA = (Namespace("http://schema.org/"), Namespace("https://schema.org/"))
BUILTIN = (str(RDF), str(RDFS), str(OWL), str(XSD))
FROM_XSD = {
    **dict.fromkeys(("string", "normalizedString", "token", "language", "anyURI", "Name", "NCName"), Range.STRING),
    **dict.fromkeys(
        ("integer", "int", "long", "short", "byte", "nonNegativeInteger", "positiveInteger", "unsignedInt"), Range.INT
    ),
    **dict.fromkeys(("decimal", "float", "double"), Range.FLOAT),
    "boolean": Range.BOOL,
    "date": Range.DATE,
    "dateTime": Range.DATETIME,
}
FROM_SCHEMA = {
    "Text": Range.STRING,
    "URL": Range.STRING,
    "Integer": Range.INT,
    "Number": Range.FLOAT,
    "Float": Range.FLOAT,
    "Boolean": Range.BOOL,
    "Date": Range.DATE,
    "DateTime": Range.DATETIME,
}
TO_XSD = {
    Range.STRING: XSD.string,
    Range.INT: XSD.integer,
    Range.FLOAT: XSD.double,
    Range.BOOL: XSD.boolean,
    Range.DATE: XSD.date,
    Range.DATETIME: XSD.dateTime,
    Range.MONEY: XSD.decimal,
    Range.ENUM: XSD.string,
    Range.POINT: XSD.string,
}
PROPERTY_KINDS = (RDF.Property, OWL.ObjectProperty, OWL.DatatypeProperty)
SKIPPED_TRAITS = (OWL.TransitiveProperty, OWL.SymmetricProperty, OWL.InverseFunctionalProperty)


def _schema(local: str) -> list[URIRef]:
    return [ns[local] for ns in SCHEMA]


def _builtin(iri: Node) -> bool:
    return any(str(iri).startswith(ns) for ns in BUILTIN)


def _text(graph: Graph, subject: Node, *predicates: URIRef) -> str:
    """The first English or untagged literal ``subject`` has under ``predicates``."""
    found = [o for p in predicates for o in graph.objects(subject, p) if isinstance(o, Literal)]
    preferred = [o for o in found if o.language in (None, "en")]
    return str((preferred or found)[0]) if found else ""


class _Ontology:
    """The classes, datatypes and properties of an RDF graph, as sets and lookups."""

    def __init__(self, graph: Graph) -> None:
        self.graph = graph
        self.datatypes = self._datatypes()
        declared = {s for kind in (OWL.Class, RDFS.Class) for s in graph.subjects(RDF.type, kind)}
        self.classes = sorted(
            (c for c in declared if is_iri(c) and not _builtin(c) and c not in self.datatypes), key=str
        )
        self.class_set = set(self.classes)
        found = {s for kind in PROPERTY_KINDS for s in graph.subjects(RDF.type, kind)}
        self.properties = sorted((p for p in found if is_iri(p) and not _builtin(p)), key=str)

    def _datatypes(self) -> set[Node]:
        found: set[Node] = {RDFS.Literal, *_schema("DataType")}
        found |= {s for dt in _schema("DataType") for s in self.graph.subjects(RDF.type, dt)}
        grown = True
        while grown:
            more = {s for s, o in self.graph.subject_objects(RDFS.subClassOf) if o in found} - found
            found |= more
            grown = bool(more)
        return found

    def _expand(self, nodes: Iterable[Node]) -> list[Node]:
        """``nodes`` with each ``owl:unionOf`` list read as its members."""
        out: list[Node] = []
        for node in nodes:
            union = self.graph.value(node, OWL.unionOf) if isinstance(node, BNode) else None
            out += list(Collection(self.graph, union)) if union is not None else [node]
        return out

    def domains(self, prop: Node) -> list[Node]:
        nodes = [*self.graph.objects(prop, RDFS.domain)]
        nodes += [o for p in _schema("domainIncludes") for o in self.graph.objects(prop, p)]
        return sorted(set(self._expand(nodes)), key=str)

    def ranges(self, prop: Node) -> list[Node]:
        nodes = [*self.graph.objects(prop, RDFS.range)]
        nodes += [o for p in _schema("rangeIncludes") for o in self.graph.objects(prop, p)]
        return sorted(set(self._expand(nodes)), key=str)

    def parents(self, cls: Node) -> list[Node]:
        return sorted((o for o in self.graph.objects(cls, RDFS.subClassOf) if o in self.class_set), key=str)

    def ancestors(self, cls: Node) -> list[Node]:
        """``cls``'s first parent, its first parent, and so on."""
        chain: list[Node] = []
        parents = self.parents(cls)
        while parents and parents[0] not in chain and parents[0] != cls:
            chain.append(parents[0])
            parents = self.parents(parents[0])
        return chain

    def range_of(self, datatype: Node) -> Range | None:
        """Invana's range for an XSD or schema.org datatype, following a schema.org datatype's parents."""
        seen: set[Node] = set()
        node: Node | None = datatype
        while node is not None and node not in seen:
            seen.add(node)
            if str(node).startswith(str(XSD)):
                return FROM_XSD.get(local_name(node))
            if any(str(node).startswith(str(ns)) for ns in SCHEMA) and local_name(node) in FROM_SCHEMA:
                return FROM_SCHEMA[local_name(node)]
            node = self.graph.value(node, RDFS.subClassOf)
        return None


def _resolve(onto: _Ontology, wanted: list[str]) -> list[Node]:
    by_name: dict[str, Node] = {}
    for c in onto.classes:
        by_name.setdefault(local_name(c), c)
        by_name[str(c)] = c
    unknown = [w for w in wanted if w not in by_name]
    if unknown:
        raise ValidationFailed(f"The ontology has no class named {', '.join(unknown)}.")
    return sorted({by_name[w] for w in wanted}, key=str)


def _every(onto: _Ontology, report: ImportReport) -> list[Node]:
    """Every class, while there are no more than ``MAX_TYPES``."""
    if len(onto.classes) > MAX_TYPES:
        raise ValidationFailed(f"The ontology has {len(onto.classes)} classes; pick up to {MAX_TYPES} with types.")
    for c in onto.classes:
        report.types.add(subject=local_name(c), kind="picked", message="Every class is read.", iri=str(c))
    return onto.classes


def _included(onto: _Ontology, types: list[str] | None, report: ImportReport) -> list[Node]:
    """The classes to map: every one, none for an empty pick, or the picked ones with what they need."""
    if types is None:
        return _every(onto, report)
    if not types:
        return []
    picked = _resolve(onto, types)
    included: dict[Node, str] = {}
    for c in picked:
        included[c] = "picked"
        for a in onto.ancestors(c):
            included.setdefault(a, f"parent of {local_name(c)}")
    for c in picked:
        for prop in onto.properties:
            if c not in onto.domains(prop):
                continue
            for r in onto.ranges(prop):
                if r in onto.class_set and r not in included:
                    included[r] = f"range of {local_name(c)}.{local_name(prop)}"
                    for a in onto.ancestors(r):
                        included.setdefault(a, f"parent of {local_name(r)}")
    for c, why in sorted(included.items(), key=lambda kv: str(kv[0])):
        kind = "picked" if why == "picked" else "pulled_in"
        report.types.add(subject=local_name(c), kind=kind, message=why, iri=str(c))
    return sorted(included, key=str)


def _names(classes: list[Node], report: ImportReport) -> dict[Node, str]:
    names: dict[Node, str] = {}
    taken: set[str] = set()
    for c in classes:
        name = base = identifier(local_name(c))
        n = 2
        while name in taken:
            name, n = f"{base}_{n}", n + 1
        if name != base:
            report.notes.add(
                subject=name, kind="renamed", message=f"{c} is named {name}; {base} was taken.", iri=str(c)
            )
        names[c] = name
        taken.add(name)
    return names


def _status(graph: Graph, subject: Node) -> Status:
    """``deprecated`` when ``subject`` is marked ``owl:deprecated true``; else ``approved``."""
    value = graph.value(subject, OWL.deprecated)
    deprecated = value is not None and str(value).strip().lower() in ("true", "1")
    return Status.DEPRECATED if deprecated else Status.APPROVED


def _datatype_property(onto: _Ontology, prop: Node, ranges: list[Node], report: ImportReport, where: str) -> Property:
    mapped = {onto.range_of(r) for r in ranges} if ranges else {Range.STRING}
    if None in mapped or len(mapped) > 1:
        reason = "no range Invana maps" if None in mapped else "a mix of ranges"
        report.notes.add(subject=where, kind="range", message=f"{where} has {reason}; read as string.", iri=str(prop))
        range_ = Range.STRING
    else:
        range_ = next(iter(mapped)) or Range.STRING
    return Property(
        name=identifier(local_name(prop)),
        range=range_,
        description=_text(onto.graph, prop, RDFS.comment),
        iri=str(prop),
        status=_status(onto.graph, prop),
    )


def _skip_constructs(onto: _Ontology, included: list[Node], names: dict[Node, str], report: ImportReport) -> None:
    graph = onto.graph
    for c in included:
        for o in graph.objects(c, RDFS.subClassOf):
            if isinstance(o, BNode):
                report.skipped.add(subject=names[c], kind="restriction", message="A restriction or class expression.")
        for o in graph.objects(c, OWL.equivalentClass):
            report.skipped.add(subject=names[c], kind="equivalence", message=f"Equivalent to {local_name(o)}.")
        for o in graph.objects(c, OWL.sameAs):
            report.skipped.add(subject=names[c], kind="same_as", message=f"The same as {o}.")
    for i in sorted(graph.subjects(RDF.type, OWL.NamedIndividual), key=str):
        report.skipped.add(subject=local_name(i), kind="individual", message="An individual, not a type.", iri=str(i))
    for trait in SKIPPED_TRAITS:
        for p in sorted(graph.subjects(RDF.type, trait), key=str):
            message = f"A {local_name(trait)}; the trait is not mapped."
            report.skipped.add(subject=local_name(p), kind="trait", message=message, iri=str(p))


def _model_name(onto: _Ontology, included: list[Node]) -> tuple[str, str]:
    ontology = next(iter(sorted(onto.graph.subjects(RDF.type, OWL.Ontology), key=str)), None)
    if ontology is not None:
        title = _text(onto.graph, ontology, RDFS.label, DCTERMS.title)
        description = _text(onto.graph, ontology, RDFS.comment, DCTERMS.description)
        if title or is_iri(ontology):
            return identifier(title or local_name(ontology)), description
    return identifier(local_name(included[0]) if included else "Ontology"), ""


def from_owl(graph: Graph, types: list[str] | None = None) -> tuple[ModelDraft, ImportReport]:
    """The classes of ``graph`` (those ``types`` pick, with what they need) as a model draft, and the report."""
    report = ImportReport()
    onto = _Ontology(graph)
    if not onto.classes:
        raise ValidationFailed("The file declares no owl:Class or rdfs:Class.")
    report.classes = sorted({local_name(c) for c in onto.classes})
    included = _included(onto, types, report)
    names = _names(included, report)
    keep = set(included)
    node_types: list[NodeTypeIn] = []
    pairs: dict[Node, list[tuple[Node, Node]]] = defaultdict(list)
    declared: dict[Node, set[str]] = {}  # class → its own property names
    for c in sorted(included, key=lambda c: (len(onto.ancestors(c)), str(c))):  # parents before their subclasses
        chain = [a for a in onto.ancestors(c) if a in keep]
        for extra in onto.parents(c)[1:]:
            message = f"Also a subclass of {local_name(extra)}; only {local_name(onto.parents(c)[0])} is mapped."
            report.notes.add(subject=names[c], kind="parent", message=message, iri=str(c))
        inherited = {n for a in chain for n in declared.get(a, set())}
        props: list[Property] = []
        for prop in onto.properties:
            if c not in onto.domains(prop):
                continue
            ranges = onto.ranges(prop)
            where = f"{names[c]}.{local_name(prop)}"
            class_ranges = [r for r in ranges if r in keep]
            if class_ranges:
                pairs[prop] += [(c, r) for r in class_ranges]
            elif any(r in onto.class_set for r in ranges):
                report.skipped.add(
                    subject=where, kind="range", message="Its range is a class not picked.", iri=str(prop)
                )
            elif identifier(local_name(prop)) in inherited | {p.name for p in props}:
                report.notes.add(subject=where, kind="inherited", message="Declared again; kept on the parent.")
            else:
                props.append(_datatype_property(onto, prop, ranges, report, where))
        key_list = onto.graph.value(c, OWL.hasKey)
        key_names = [identifier(local_name(k)) for k in Collection(onto.graph, key_list)] if key_list else []
        props = [
            p.model_copy(update={"key": True, "required": True}) if key_names[:1] == [p.name] else p for p in props
        ]
        declared[c] = {p.name for p in props}
        if not any(p.key for p in props) and not any(onto.graph.value(a, OWL.hasKey) for a in chain):
            report.notes.add(subject=names[c], kind="no_key", message="No owl:hasKey; pick a key before publish.")
        parent = chain[0] if chain else None
        node_types.append(
            NodeTypeIn(
                name=names[c],
                description=_text(graph, c, RDFS.comment),
                iri=str(c),
                extends=names[parent] if parent is not None else None,
                status=_status(graph, c),
                properties=props,
            )
        )
    _skip_constructs(onto, included, names, report)
    edge_types = _edge_types(onto, pairs, names)
    name, description = _model_name(onto, included)
    return ModelDraft(name=name, description=description, node_types=node_types, edge_types=edge_types), report


def _edge_types(
    onto: _Ontology, pairs: dict[Node, list[tuple[Node, Node]]], names: dict[Node, str]
) -> list[EdgeTypeIn]:
    taken = set(names.values())
    edges: list[EdgeTypeIn] = []
    for prop in sorted(pairs, key=str):
        base = identifier(local_name(prop))
        for source, target in pairs[prop]:
            name = base if len(pairs[prop]) == 1 and base not in taken else f"{base}_{names[source]}_{names[target]}"
            name = identifier(name)
            taken.add(name)
            edges.append(
                EdgeTypeIn(
                    name=name,
                    type=base,
                    source=names[source],
                    target=names[target],
                    description=_text(onto.graph, prop, RDFS.comment),
                    iri=str(prop),
                    status=_status(onto.graph, prop),
                )
            )
    return edges


# ── out ─────────────────────────────────────────────────────────────────────


def model_iri(name: str) -> str:
    """The IRI a model is written under; the same ``id`` its LinkML export carries."""
    return f"https://invana.io/models/{name}"


def _one_or_union(graph: Graph, subject: Node, predicate: URIRef, members: list[Node]) -> None:
    if len(members) == 1:
        graph.add((subject, predicate, members[0]))
        return
    union = BNode()
    graph.add((union, RDF.type, OWL.Class))
    graph.add((union, OWL.unionOf, Collection(graph, BNode(), members).uri))
    graph.add((subject, predicate, union))


def class_iris(name: str, content: Content) -> dict:
    """Each node type's class IRI: its ``iri``, else the model's namespace and its name."""
    ns = Namespace(f"{model_iri(name)}#")
    return {t.key: URIRef(t.iri) if t.iri else ns[t.name] for t in content.node_types}


def property_iri(name: str, p: Property) -> URIRef:
    """A property's IRI: its ``iri``, else the model's namespace and its name."""
    return URIRef(p.iri) if p.iri else Namespace(f"{model_iri(name)}#")[p.name]


def to_owl(name: str, description: str, content: Content) -> Graph:
    """``content`` as an OWL ontology: classes, datatype and object properties, subclasses and keys."""
    graph = Graph()
    ns = Namespace(f"{model_iri(name)}#")
    graph.bind("owl", OWL)
    graph.bind(name.lower(), ns)
    ontology = URIRef(model_iri(name))
    graph.add((ontology, RDF.type, OWL.Ontology))
    graph.add((ontology, RDFS.label, Literal(name)))
    if description:
        graph.add((ontology, RDFS.comment, Literal(description)))
    classes = class_iris(name, content)
    _datatype_properties(graph, name, content, classes)
    _object_properties(graph, ns, content, classes)
    return graph


def _deprecate(graph: Graph, subject: Node, statuses: list[Status]) -> None:
    """Mark ``subject`` ``owl:deprecated true`` when every type or property written as it is deprecated."""
    if statuses and all(s is Status.DEPRECATED for s in statuses):
        graph.add((subject, OWL.deprecated, Literal(True)))


def _datatype_properties(graph: Graph, name: str, content: Content, classes: dict) -> None:
    """Each node type as a class, and its own properties as datatype properties on it."""
    data: dict[URIRef, tuple[Range, list[Node], list[Status]]] = {}
    for t in content.node_types:
        c = classes[t.key]
        graph.add((c, RDF.type, OWL.Class))
        graph.add((c, RDFS.label, Literal(t.name)))
        if t.description:
            graph.add((c, RDFS.comment, Literal(t.description)))
        _deprecate(graph, c, [t.status])
        if t.extends in classes:
            graph.add((c, RDFS.subClassOf, classes[t.extends]))
        keys = [property_iri(name, p) for p in t.properties if p.key]
        if keys:
            graph.add((c, OWL.hasKey, Collection(graph, BNode(), keys).uri))
        for p in t.properties:
            _, domains, statuses = data.setdefault(property_iri(name, p), (p.range, [], []))
            domains.append(c)
            statuses.append(p.status)
    for iri, (range_, domains, statuses) in data.items():
        graph.add((iri, RDF.type, OWL.DatatypeProperty))
        _deprecate(graph, iri, statuses)
        _one_or_union(graph, iri, RDFS.domain, domains)
        graph.add((iri, RDFS.range, TO_XSD[range_]))


def _object_properties(graph: Graph, ns: Namespace, content: Content, classes: dict) -> None:
    """Each edge type as an object property from its source class to its target class."""
    objects: dict[URIRef, tuple[list[Node], list[Node], list[Status]]] = {}
    for e in content.edge_types:
        iri = URIRef(e.iri) if e.iri else ns[e.name]
        domains, ranges, statuses = objects.setdefault(iri, ([], [], []))
        statuses.append(e.status)
        for into, key in ((domains, e.source_key), (ranges, e.target_key)):
            if key in classes and classes[key] not in into:
                into.append(classes[key])
    for iri, (domains, ranges, statuses) in objects.items():
        graph.add((iri, RDF.type, OWL.ObjectProperty))
        _deprecate(graph, iri, statuses)
        if domains:
            _one_or_union(graph, iri, RDFS.domain, domains)
        if ranges:
            _one_or_union(graph, iri, RDFS.range, ranges)


def left_behind(content: Content) -> list[str]:
    """What an OWL or SHACL file of ``content`` does not carry, for its header comment."""
    found = ["the database mapping (labels, keys, relationship types)", "indexes"]
    found += [f"abstract {t.name}" for t in content.node_types if t.abstract]
    found += [f"{e.name}.{p.name}" for e in content.edge_types for p in e.properties]
    tags = sorted(
        {
            g
            for t in [*content.node_types, *content.edge_types]
            for g in [*t.tags, *(x for p in t.properties for x in p.tags)]
        }
    )
    if tags:
        found.append(f"tags ({', '.join(tags)})")
    return found
