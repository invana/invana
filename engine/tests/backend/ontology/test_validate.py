"""A version is valid only when no property is stored under a provenance key."""

from invana.backend.ontology.models.base import Content, NodeTypeShape, Property
from invana.backend.ontology.models.validate import validate_content


def _airport(*extra: Property) -> Content:
    return Content(node_types=[NodeTypeShape(name="airport", properties=[Property(name="code", key=True), *extra])])


def test_a_property_stored_under_an_inv_key_is_refused_and_any_other_key_passes() -> None:
    refused = validate_content(_airport(Property(name="loaded_by", property="_inv_load_id")))
    passed = validate_content(_airport(Property(name="inventory", property="inventory")))

    assert [(i.code, i.where) for i in refused] == [("property.reserved", "airport.loaded_by")]
    assert passed == []
