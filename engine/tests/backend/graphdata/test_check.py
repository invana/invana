"""A load's rows are read against the model, each refused row with its reasons; a mapping that cannot run is refused."""

import uuid

import pytest

from invana.backend.graphdata.check import (
    Checker,
    Mapping,
    Target,
    check_ends,
    check_held,
    check_mapping,
    check_new,
    unique_key,
)
from invana.backend.graphdata.errors import MappingInvalid, NoKeyColumn, RangeUnsupported
from invana.backend.ontology.models.base import Constraint, EdgeTypeShape, NodeTypeShape, Property

AIRPORT = NodeTypeShape(
    name="airport",
    properties=[
        Property(name="code", key=True),
        Property(name="icao", unique=True),
        Property(name="name", required=True),
        Property(name="runways", range="int", constraint=Constraint(min=1, max=8)),
        Property(name="elevation", range="float"),
        Property(name="hub", range="bool"),
        Property(name="opened", range="date"),
        Property(name="checked", range="datetime"),
        Property(name="size", range="enum", values=["small", "large"]),
        Property(name="tags", multivalued=True),
        Property(name="location", range="point"),
    ],
)
MAPPING = Mapping(
    columns={c: c for c in ["code", "icao", "name", "runways", "elevation", "hub", "opened", "checked", "size", "tags"]}
    | {"website": None},
    points={"location": ("lat", "lon")},
)
COLUMNS = [*MAPPING.columns, "lat", "lon"]


def _codes(checked: object) -> list[tuple[int, str]]:
    return [(r.row, r.code) for r in checked.refusals]  # type: ignore[attr-defined]


def test_every_range_is_read_from_text_and_json_alike() -> None:
    checker = Checker(Target.node(AIRPORT), MAPPING)
    row = {
        "code": "BER",
        "icao": "EDDB",
        "name": "Berlin Brandenburg",
        "runways": "2.0",
        "elevation": "157",
        "hub": "yes",
        "opened": "2020-10-31",
        "checked": "2026-11-24T10:02:00",
        "size": "large",
        "tags": "hub | capital",
        "website": "ber.de",
        "lat": "52.3667",
        "lon": 13.5033,
    }

    checked = checker.check(1, row)

    assert checked.ok and checked.record_key == "BER"
    assert checked.values == {
        "code": "BER",
        "icao": "EDDB",
        "name": "Berlin Brandenburg",
        "runways": 2,
        "elevation": 157.0,
        "hub": True,
        "opened": "2020-10-31",
        "checked": "2026-11-24T10:02:00+00:00",
        "size": "large",
        "tags": ["hub", "capital"],
        "location": {"lat": 52.3667, "lon": 13.5033},
    }
    assert checker.check(2, {"code": "TXL", "name": "Tegel", "runways": ""}).values == {"code": "TXL", "name": "Tegel"}


def test_each_check_refuses_its_row_with_a_reason_and_the_rest_pass() -> None:
    target = Target.node(AIRPORT)
    checker = Checker(target, MAPPING)
    rows = [
        {"code": "", "name": "No key"},
        {"code": "KIR", "name": "Kerry", "runways": "two"},
        {"code": "ORK", "name": "Cork", "opened": "1961"},
        {"code": "SNN", "name": "Shannon", "size": "huge"},
        {"code": "DUB", "name": "Dublin", "runways": "0", "icao": "EIDW"},
        {"code": "NOC", "name": "Knock", "runways": "9", "icao": "EIDW"},
        {"code": "KIR", "name": "Kerry again"},
        {"code": "GWY", "name": "Galway"},
    ]

    checked = [checker.check(n, row) for n, row in enumerate(rows, 1)]
    new = check_new(target, checker.check(9, {"code": "WAT"}), {"code": "WAT"})
    held = check_held(checked[7], {"icao": {unique_key("EICM"): "SXL"}}, rows[7])
    taken = check_held(
        checker.check(10, {"code": "CFN", "name": "Donegal", "icao": "EICM"}), {"icao": {unique_key("EICM"): "SXL"}}, {}
    )

    assert [c for r in checked for c in _codes(r)] == [
        (1, "row.no_key"),
        (2, "value.range"),
        (3, "value.range"),
        (4, "value.enum"),
        (5, "value.min"),
        (6, "value.max"),
        (6, "value.unique"),
        (7, "row.repeated_key"),
    ]
    assert checked[1].refusals[0].message == "runways is “two”, not a whole number"
    assert checked[6].refusals[0].message == "KIR is on row 2 already"
    assert checked[7].ok and held == []
    assert [(r.code, r.property) for r in new] == [("value.required", "name")]
    assert [(r.code, r.message) for r in taken] == [("value.unique", "icao “EICM” is held by SXL")]


def test_an_edge_row_names_both_ends_and_one_that_reaches_no_record_is_refused() -> None:
    route = EdgeTypeShape(
        name="route", source_key=uuid.uuid4(), target_key=uuid.uuid4(), properties=[Property(name="km", range="int")]
    )
    target = Target.edge(route, AIRPORT, AIRPORT)
    checker = Checker(target, Mapping(columns={"km": "km"}, source="from", target="to"))

    checked = checker.check(1, {"from": "BER", "to": "XXX", "km": "512"})
    ends = check_ends(target, checked, source_held=True, target_held=False, row={})

    assert (checked.record_key, checked.source, checked.target, checked.values) == (
        "BER→XXX",
        "BER",
        "XXX",
        {"km": 512},
    )
    assert [(r.code, r.message) for r in ends] == [
        ("edge.no_endpoint", "to XXX names no record; route joins BER to XXX")
    ]
    assert _codes(checker.check(2, {"from": "BER", "to": ""})) == [(2, "row.no_key")]


@pytest.mark.parametrize(
    ("mapping", "columns", "protocol", "error"),
    [
        (Mapping(columns={"code": "code", "iata": "iata"}), ["code", "iata"], "cypher", MappingInvalid),
        (Mapping(columns={"code": "code", "gone": "name"}), ["code"], "cypher", MappingInvalid),
        (Mapping(columns={"code": "code", "a": "name", "b": "name"}), ["code", "a", "b"], "cypher", MappingInvalid),
        (Mapping(columns={"name": "name"}), ["name"], "cypher", NoKeyColumn),
        (
            Mapping(columns={"code": "code"}, points={"location": ("lat", "lon")}),
            ["code", "lat", "lon"],
            "gremlin",
            RangeUnsupported,
        ),
    ],
    ids=["unknown property", "missing column", "one property twice", "no key column", "point on gremlin"],
)
def test_a_mapping_the_load_cannot_run_is_refused(
    mapping: Mapping, columns: list[str], protocol: str, error: type[Exception]
) -> None:
    with pytest.raises(error):
        check_mapping(Target.node(AIRPORT), mapping, columns, protocol)
    check_mapping(Target.node(AIRPORT), MAPPING, COLUMNS, "cypher")  # the full mapping runs
