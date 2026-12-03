"""A node type extends one parent: it inherits its properties, and a read of the parent matches its subtypes."""

import uuid

import pytest

from invana.backend.connectors.sources.graph.base import IndexInfo, IndexKind
from invana.backend.graphdata.errors import AbstractType
from invana.backend.graphdata.run import into
from invana.backend.ontology.models.base import Content, Model, NodeTypeShape, Property
from invana.backend.ontology.models.diff import diff
from invana.backend.ontology.models.hierarchy import effective, flatten
from invana.backend.ontology.models.publish import shared_uniques, wanted_indexes
from invana.backend.ontology.models.validate import validate_content
from invana.backend.ontology.scope.guardrails import resolve_target


def _organizations(*, org: list[Property], airline: list[Property], abstract: bool = True) -> Content:
    organization = NodeTypeShape(name="Organization", abstract=abstract, properties=org)
    airline_type = NodeTypeShape(name="Airline", extends=organization.key, properties=airline)
    domain = [Property(name="domain", key=True)]
    publisher = NodeTypeShape(name="Publisher", extends=organization.key, properties=domain)
    return Content(node_types=[organization, airline_type, publisher])


def test_a_subtype_inherits_its_parents_properties_and_the_parent_reads_its_subtypes_labels() -> None:
    content = _organizations(
        org=[Property(name="name", unique=True), Property(name="url")], airline=[Property(name="iata", key=True)]
    )
    organization, airline, _ = content.node_types
    types = effective(content)

    assert [p.name for p in types[airline.key].properties] == ["name", "url", "iata"]
    assert types[organization.key].labels == ("Airline", "Publisher")
    assert validate_content(content) == []
    assert IndexInfo(label="Airline", keys=("name",), kind=IndexKind.UNIQUE) in wanted_indexes(content)
    assert {i.label for i in wanted_indexes(content)} == {"Airline", "Publisher"}
    assert [(c.where, c.rule) for c in shared_uniques(content)] == [("Organization.name", "shared")]


def test_a_change_to_a_parent_shows_on_each_subtype() -> None:
    before = _organizations(org=[Property(name="name")], airline=[Property(name="iata", key=True)])
    after = before.model_copy(deep=True)
    after.node_types[0].properties.append(Property(name="url"))

    assert {(c.kind, c.where) for c in diff(before, after)} == {
        ("added", "Organization.url"),
        ("added", "Airline.url"),
        ("added", "Publisher.url"),
    }


def test_a_cycle_a_missing_parent_a_redefined_property_and_a_second_key_are_refused() -> None:
    keyed = _organizations(
        org=[Property(name="name", key=True)],
        airline=[Property(name="name"), Property(name="iata", key=True)],
        abstract=False,
    )
    a, b = NodeTypeShape(name="A", properties=[Property(name="id", key=True)]), NodeTypeShape(name="B")
    a.extends, b.extends = b.key, a.key
    gone = NodeTypeShape(name="Gone").key
    orphan = NodeTypeShape(name="Orphan", extends=gone, properties=[Property(name="id", key=True)])

    issues = {(i.code, i.where) for i in validate_content(keyed)}
    cycle = {(i.code, i.where) for i in validate_content(Content(node_types=[a, b, orphan]))}

    assert ("property.inherited", "Airline.name") in issues
    assert ("type.many_keys", "Airline") in issues
    assert ("type.many_keys", "Publisher") in issues
    assert {("extends.cycle", "A"), ("extends.cycle", "B"), ("extends.missing", "Orphan")} <= cycle


def test_a_guardrail_on_a_parent_covers_its_subtypes_and_an_abstract_type_takes_no_load() -> None:
    content = flatten(_organizations(org=[Property(name="email")], airline=[Property(name="iata", key=True)]))
    organization = content.node_types[0]
    model = Model(name="Carriers", graph_id=uuid.uuid4())

    matched = [(t, p) for t, p, _ in resolve_target("Carriers.Organization.email", [(model, content)])]

    assert matched == [
        ("Carriers.Organization", "email"),
        ("Carriers.Airline", "email"),
        ("Carriers.Publisher", "email"),
    ]
    with pytest.raises(AbstractType):
        into(content, organization.key)
