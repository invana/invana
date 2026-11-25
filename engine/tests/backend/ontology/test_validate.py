"""A version is valid only when no property is stored under a provenance key, and each type's geo names two numbers."""

from invana.backend.ontology.models.base import Content, Geo, NodeTypeShape, Property, Range
from invana.backend.ontology.models.hierarchy import effective
from invana.backend.ontology.models.validate import suggest_geo, validate_content


def _airport(*extra: Property) -> Content:
    return Content(node_types=[NodeTypeShape(name="airport", properties=[Property(name="code", key=True), *extra])])


def test_a_property_stored_under_an_inv_key_is_refused_and_any_other_key_passes() -> None:
    refused = validate_content(_airport(Property(name="loaded_by", property="_inv_load_id")))
    passed = validate_content(_airport(Property(name="inventory", property="inventory")))

    assert [(i.code, i.where) for i in refused] == [("property.reserved", "airport.loaded_by")]
    assert passed == []


def test_a_geo_on_two_numbers_passes_is_inherited_and_suggested_and_a_text_or_half_one_is_refused() -> None:
    lat, lon = Property(name="lat", range=Range.FLOAT), Property(name="lon", range=Range.FLOAT)
    city = Property(name="city")
    place = NodeTypeShape(name="place", abstract=True, geo=Geo(lat="lat", lon="lon"), properties=[lat, lon])
    airport = NodeTypeShape(name="airport", extends=place.key, properties=[Property(name="code", key=True), city])
    placed = Content(node_types=[place, airport])
    text = _airport(lat, city).model_copy(deep=True)
    text.node_types[0].geo = Geo(lat="lat", lon="city")
    half = _airport(lat).model_copy(deep=True)
    half.node_types[0].geo = Geo(lat="lat")

    assert validate_content(placed) == []
    assert (effective(placed)[airport.key].geo, effective(placed)[airport.key].geo_from) == (place.geo, "place")
    assert suggest_geo([Property(name="latitude", range=Range.FLOAT), Property(name="lng", range=Range.INT)]) == Geo(
        lat="latitude", lon="lng"
    )
    assert [(i.code, i.where) for i in validate_content(text)] == [("geo.bad_range", "airport.geo.lon")]
    assert [i.code for i in validate_content(half)] == ["geo.half"]
