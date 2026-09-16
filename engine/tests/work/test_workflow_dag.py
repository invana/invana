"""The DAG the workflow canvas draws (docs/for-developers/modules/agents/spec.md).

The claim under test is a narrow one: the picture is the **partial order**, not
the stored list. A spec is a list because the interpreter walks one, but "runs
at index 4" is not "must run after index 3" — and drawing the second when only
the first is true is the bug these tests exist to keep out.
"""

from __future__ import annotations

from invana.apps.agents.registry import NL_COMPARE, NL_SINGLE
from invana.apps.workflows.dag import dag_for
from invana.apps.workflows.models import Workflow
from invana.runtime.catalogue import CATALOGUE

#: `requires` is the catalogue's, handed down the way the manager hands it —
#: the picture is drawn against the same line the validator enforces.
REQUIRES = {key: entry.requires for key, entry in CATALOGUE.items()}


def _workflow(template) -> Workflow:
    return Workflow(
        graph_id="g",
        key=template.key,
        version=template.version,
        spec={"steps": [dict(s) for s in template.steps]},
    )


def test_independent_branches_share_a_depth_and_converge() -> None:
    """`nl-compare` reads the graph twice; neither reading waits on the other."""
    nodes, edges = dag_for(_workflow(NL_COMPARE), requires=REQUIRES)
    depth = {n["id"]: n["depth"] for n in nodes}

    # The two translations are roots — the list puts `translate_b` fourth, and
    # that is not a dependency.
    assert depth["translate_a"] == depth["translate_b"] == 0
    assert depth["validate_a"] == depth["validate_b"] == 1
    assert depth["execute_a"] == depth["execute_b"] == 2

    order = {(e["source"], e["target"]) for e in edges if e["kind"] == "order"}
    assert ("execute_a", "translate_b") not in order, "the list order is not a dependency"

    # Both branches feed the step that summarises them, which is what makes the
    # picture converge instead of dangle.
    assert ("execute_a", "shape_for_canvas") in order
    assert ("execute_b", "shape_for_canvas") in order
    assert depth["shape_for_canvas"] == 3
    assert depth["verify_result"] == 4


def test_bindings_and_require_are_different_edges() -> None:
    """A binding says *this feeds that*; a require says *this comes first*."""
    _, edges = dag_for(_workflow(NL_COMPARE), requires=REQUIRES)
    bindings = {(e["source"], e["target"]): e["label"] for e in edges if e["kind"] == "binding"}

    # `${steps.translate_a.query}` → `query`: the field keeps its name, so the
    # label says it once rather than "query → query".
    assert bindings[("translate_a", "validate_a")] == "query"
    assert bindings[("translate_a", "execute_a")] == "query"

    # The require rule resolves to *branch A's* validation, not branch B's.
    requires = {(e["source"], e["target"]) for e in edges if e["label"] == "require"}
    assert ("validate_a", "execute_a") in requires
    assert ("validate_b", "execute_b") in requires
    assert ("validate_a", "execute_b") not in requires


def test_a_linear_template_stays_linear() -> None:
    """Nothing is invented: a chain with no branches draws as a chain."""
    nodes, edges = dag_for(_workflow(NL_SINGLE), requires=REQUIRES)
    assert [n["depth"] for n in nodes] == [0, 1, 2, 3, 4]
    assert len(edges) == len(nodes) - 1
