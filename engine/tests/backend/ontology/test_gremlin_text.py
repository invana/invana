"""Typed Gremlin read into a plan by names: what reads, where it was written, and what a plan cannot say."""

from invana.backend.ontology.queryplan.text.gremlin import read_gremlin


def test_a_traversal_with_predicates_reads_into_a_plan_and_each_part_maps_to_its_line() -> None:
    read = read_gremlin(
        "g.V().hasLabel('Port').has('code', within('JFK', 'LHR'))\n"
        "  .in('ROUTE').hasLabel('Ports.Port').has('opened', P.lt('1947-01-01'))\n"
        "  .out('SERVES')\n"
        "  .limit(10).valueMap('iata')"
    )

    assert read.issues == []
    assert read.plan is not None
    assert read.plan.model_dump(exclude_defaults=True) == {
        "start": {"type": "Port", "where": [{"property": "code", "op": "in", "value": ["JFK", "LHR"]}]},
        "steps": [
            {
                "via": "ROUTE",
                "direction": "in",
                "to": "Ports.Port",
                "where": [{"property": "opened", "op": "lt", "value": "1947-01-01"}],
            },
            {"via": "SERVES", "to": ""},  # parse_text fills it from SERVES's other end
        ],
        "limit": 10,
    }
    assert read.at["start"] == (1, 16) and read.at["steps[0]"] == (2, 7) and read.at["steps[0].where[0]"] == (2, 39)
    assert read.at["steps[1].to"] == (3, 8) and read.at["limit"] == (4, 10)
    assert [(r.node, r.property, r.at) for r in read.returns] == [(2, "iata", (4, 23))]


def test_every_step_a_plan_cannot_take_is_refused_on_its_line_and_a_bad_source_is_a_syntax_issue() -> None:
    read = read_gremlin(
        "g.V().hasLabel('Port')\n"
        "  .repeat(out('ROUTE')).times(2)\n"
        "  .has('code', startingWith('J'))\n"
        "  .out('ROUTE').drop()"
    )
    bad = read_gremlin("graph.V()")

    assert read.plan is not None and read.plan.start.type == "Port"
    assert [(i.code, i.line, i.column) for i in read.issues] == [
        ("plan.unsupported", 2, 4),  # repeat
        ("plan.unsupported", 2, 25),  # times
        ("plan.unsupported", 3, 16),  # startingWith
        ("plan.unsupported", 4, 17),  # drop
    ]
    assert (bad.plan, [(i.code, i.line) for i in bad.issues]) == (None, [("plan.syntax", 1)])
