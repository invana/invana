"""Typed Cypher read into a plan by names: what reads, where it was written, and what a plan cannot say."""

from invana.backend.ontology.queryplan.text.cypher import read_cypher


def test_a_path_with_filters_reads_into_a_plan_and_each_part_maps_to_its_line() -> None:
    read = read_cypher(
        "MATCH (a:Port {code: 'JFK'})<-[:ROUTE]-(b:`Ports.Port`)\n"
        "      -[:anchor]-(h:Hub)\n"
        "WHERE h.lat >= -1.5e1 AND h.iata IN ['LHR', \"JFK\"]\n"
        "RETURN a, h.iata AS iata LIMIT 10"
    )

    assert read.issues == []
    assert read.plan is not None
    assert read.plan.model_dump(exclude_defaults=True) == {
        "start": {"type": "Port", "where": [{"property": "code", "op": "eq", "value": "JFK"}]},
        "steps": [
            {"via": "ROUTE", "direction": "in", "to": "Ports.Port"},
            {
                "via": "anchor",
                "direction": "both",
                "to": "Hub",
                "where": [
                    {"property": "lat", "op": "gte", "value": -15.0},
                    {"property": "iata", "op": "in", "value": ["LHR", "JFK"]},
                ],
            },
        ],
        "limit": 10,
    }
    assert read.at["steps[0]"] == (1, 33) and read.at["steps[1].to"] == (2, 21)
    assert read.at["steps[1].where[1]"] == (3, 27) and read.at["limit"] == (4, 32)
    assert [(r.node, r.property, r.at) for r in read.returns] == [(2, "iata", (4, 13))]


def test_everything_a_plan_cannot_say_is_named_at_once_on_its_line() -> None:
    read = read_cypher(
        "CALL db.labels() YIELD label\n"
        "MATCH (a:Port)-[*1..3]->(b), (c:Hub)\n"
        "WHERE a.code = $code OR NOT a.name IS NULL\n"
        "RETURN count(a) ORDER BY a.code LIMIT 500;\n"
        "MATCH (x) DETACH DELETE x"
    )

    assert read.plan is not None and read.plan.steps == []  # the start reads; the untyped step stops the path
    assert [(i.code, i.line, i.column) for i in read.issues] == [
        ("plan.unsupported", 1, 1),  # CALL
        ("plan.unsupported", 2, 15),  # a relationship without a type
        ("plan.unsupported", 2, 17),  # *1..3
        ("plan.unsupported", 2, 25),  # (b) without a type
        ("plan.unsupported", 2, 28),  # a second pattern
        ("plan.unsupported", 3, 16),  # $code
        ("plan.unsupported", 3, 22),  # OR
        ("plan.unsupported", 3, 25),  # NOT
        ("plan.unsupported", 4, 8),  # count
        ("plan.unsupported", 4, 17),  # ORDER BY
        ("plan.unsupported", 4, 39),  # LIMIT above 200
        ("plan.unsupported", 5, 1),  # a second statement
    ]


def test_text_that_is_not_cypher_is_one_syntax_issue_and_no_plan() -> None:
    unclosed, dangling = read_cypher("MATCH (a:Port)\nRETURN 'a"), read_cypher("MATCH (a:Port) RETURN a +")

    assert (unclosed.plan, [(i.code, i.line, i.column) for i in unclosed.issues]) == (None, [("plan.syntax", 2, 8)])
    assert (dangling.plan, [(i.code, i.line, i.column) for i in dangling.issues]) == (None, [("plan.syntax", 1, 25)])
