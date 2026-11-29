"""OWL and RDFS read into a draft, and a version written as OWL and SHACL."""

from pathlib import Path

import pytest

from invana.backend.core.errors import ValidationFailed
from invana.backend.ontology.exchange import Format, read, write
from invana.backend.ontology.exchange.rdf import Syntax
from invana.backend.ontology.models.base import Content, EdgeTypeShape, NodeTypeShape, Property, Range, Status
from invana.backend.ontology.templates.base import load_starter

AVIATION = (Path(__file__).parent / "fixtures" / "aviation.ttl").read_text()


def _content(name: str) -> Content:
    """A starter as a stored version would hold it."""
    draft = load_starter(name)
    nodes = [NodeTypeShape(name=n.name, label=n.label, properties=n.properties) for n in draft.node_types]
    keys = {n.name: n.key for n in nodes}
    edges = [
        EdgeTypeShape(name=e.name, type=e.type, source_key=keys[e.source], target_key=keys[e.target])
        for e in draft.edge_types
    ]
    return Content(node_types=nodes, edge_types=edges)


def test_an_ontology_reads_as_types_a_subtype_a_key_and_edge_types_and_a_pick_pulls_in_what_it_needs() -> None:
    draft, report = read(Format.OWL, AVIATION)
    picked, picked_report = read(Format.OWL, AVIATION, ["Airline"])
    types = {t.name: t for t in draft.node_types}

    assert draft.name == "Aviation"
    assert types["Airline"].extends == "Organization"
    assert [(p.name, p.range, p.key) for p in types["Airline"].properties] == [
        ("founded", Range.DATE, False),
        ("iata", Range.STRING, True),
    ]
    assert types["Airline"].iri == "https://example.org/aviation#Airline"
    assert {(e.name, e.source, e.target) for e in draft.edge_types} == {
        ("hubAt", "Airline", "Airport"),
        ("operates_Airline_Aircraft", "Airline", "Aircraft"),
        ("operates_Airport_Aircraft", "Airport", "Aircraft"),
    }
    assert [(n.subject, n.kind) for n in report.skipped.items] == [("Airline", "restriction")]
    assert {(n.subject, n.kind) for n in picked_report.types.items} == {
        ("Airline", "picked"),
        ("Organization", "pulled_in"),
        ("Airport", "pulled_in"),
        ("Aircraft", "pulled_in"),
    }
    assert read(Format.OWL, AVIATION, ["Airline"]) == (picked, picked_report)


def test_a_version_written_as_owl_reads_back_and_its_shacl_holds_its_rules() -> None:
    content = _content("airroutes")
    content.node_types[0].properties.append(Property(name="status", range=Range.ENUM, values=["open", "closed"]))

    owl = write(Format.OWL, "AirRoutes", "Airports and routes", content)
    back, _ = read(Format.OWL, owl)
    shacl = write(Format.SHACL, "AirRoutes", "", content)

    assert owl.startswith("# AirRoutes, written by Invana.")
    assert {t.name for t in back.node_types} == {t.name for t in content.node_types}
    assert {(e.type, e.source, e.target) for e in back.edge_types} == {
        (e.db_type, content.node_type(e.source_key).name, content.node_type(e.target_key).name)  # type: ignore[union-attr]
        for e in content.edge_types
    }
    assert "sh:minCount 1" in shacl and '"closed"' in shacl
    assert write(Format.OWL, "AirRoutes", "", content, Syntax.JSON_LD).lstrip().startswith("[")


def test_status_and_tags_round_trip_through_linkml_and_owl_carries_deprecated() -> None:
    content = _content("airroutes")
    airport = content.node_types[0]
    airport.status, airport.tags = Status.DEPRECATED, ["reference-data"]
    airport.properties[1].status, airport.properties[1].tags = Status.DEPRECATED, ["pii"]

    linkml, _ = read(Format.LINKML, write(Format.LINKML, "AirRoutes", "", content))
    owl = write(Format.OWL, "AirRoutes", "", content)
    back, _ = read(Format.OWL, owl)
    again = next(t for t in linkml.node_types if t.name == airport.name)
    from_owl = next(t for t in back.node_types if t.name == airport.name)

    assert (again.status, again.tags) == (Status.DEPRECATED, ["reference-data"])
    assert (again.properties[1].status, again.properties[1].tags) == (Status.DEPRECATED, ["pii"])
    assert from_owl.status is Status.DEPRECATED and "tags (pii, reference-data)" in owl


@pytest.mark.parametrize(
    ("text", "types", "message"),
    [
        ("", None, "empty"),
        ("@prefix : <x> . :a :b", None, "not Turtle"),
        ('{"@context": "https://schema.org/", "@id": "x"}', None, "remote @context"),
        ('{"@graph": [{"@context": ["https://e.org/c.jsonld"], "@id": "x"}]}', None, "remote @context"),
        ("".join(f"<https://e.org/C{i}> a <http://www.w3.org/2002/07/owl#Class> .\n" for i in range(501)), None, "501"),
        (AVIATION, ["Spaceship"], "no class named Spaceship"),
    ],
)
def test_an_empty_broken_remote_or_unpicked_ontology_is_refused(
    text: str, types: list[str] | None, message: str
) -> None:
    with pytest.raises(ValidationFailed, match=message):
        read(Format.OWL, text, types)
