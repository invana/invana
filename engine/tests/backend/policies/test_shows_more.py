"""Whether a save lets an agent see more: what each field, path, record and tool ends up with, before and after."""

import itertools
import random
import time
import uuid

import pytest

from invana.backend.ontology.models.base import Content, Model, NodeTypeShape, Property
from invana.backend.ontology.queryplan.ir import Filter
from invana.backend.policies.compiled import access_of, matches
from invana.backend.policies.models import FileAccess, Level, Mode
from invana.backend.policies.paths import opens_more
from invana.backend.policies.store import (
    FieldLevel,
    ModelLevel,
    PathAccess,
    PolicyIn,
    ToolMode,
    WhichRecords,
    shows_more,
)

STORE = uuid.uuid4()
NONE, READ, WRITE = FileAccess.NONE, FileAccess.READ, FileAccess.READ_WRITE
READABLE, MASKED, HIDDEN = Level.READABLE, Level.MASKED, Level.HIDDEN
OPEN = Filter(property="f", op="eq", value="open")
RECENT = Filter(property="g", op="eq", value="2026")

_T = NodeTypeShape(name="T", properties=[Property(name="f", tags=["pii"]), Property(name="g")])
_SUB = NodeTypeShape(name="Sub", parent="T", properties=[Property(name="h")])
PUBLISHED = {"g": [(Model(id=uuid.uuid4(), name="M", graph_id=uuid.uuid4()), Content(node_types=[_T, _SUB]))]}


def _tabs(
    default: Level | None = None,
    fields: dict[str, Level] | None = None,
    *,
    where: list[Filter] | None = None,
    paths: dict[str, FileAccess] | None = None,
    tools: dict[tuple[uuid.UUID | None, str], Mode] | None = None,
) -> PolicyIn:
    return PolicyIn(
        name="p",
        models=[ModelLevel(graph="g", model="M", default_level=default)] if default else [],
        fields=[FieldLevel(graph="g", target=t, level=lv) for t, lv in (fields or {}).items()],
        records=[WhichRecords(graph="g", type="M.T", where=where)] if where else [],
        paths=[PathAccess(connection_id=STORE, path=p, access=a) for p, a in (paths or {}).items()],
        tools=[ToolMode(connection_id=c, tool=t, mode=m) for (c, t), m in (tools or {}).items()],
    )


# Each pair is a widening, so its opposite narrows.
WIDENINGS = {
    "a field row under a Hidden type": (
        _tabs(READABLE, {"M.T": HIDDEN}),
        _tabs(READABLE, {"M.T": HIDDEN, "M.T.f": READABLE}),
    ),
    "a Hidden type row removed": (_tabs(READABLE, {"M.T": HIDDEN}), _tabs(READABLE)),
    "a Hidden type row removed above its subtype": (
        _tabs(READABLE, {"M.T": HIDDEN, "M.Sub": MASKED}),
        _tabs(READABLE, {"M.Sub": MASKED}),
    ),
    "a Hidden tag row removed": (_tabs(READABLE, {"tag:pii": HIDDEN}), _tabs(READABLE)),
    "a more specific row over a tag's": (
        _tabs(READABLE, {"tag:pii": HIDDEN}),
        _tabs(READABLE, {"tag:pii": HIDDEN, "*.f": MASKED}),
    ),
    "a model added": (_tabs(), _tabs(HIDDEN)),
    "a model's default raised": (_tabs(MASKED), _tabs(READABLE)),
    "a None path removed": (
        _tabs(paths={"cases/**": READ, "cases/sealed/**": NONE}),
        _tabs(paths={"cases/**": READ}),
    ),
    "a None path narrowed": (
        _tabs(paths={"cases/**": READ, "cases/sealed/**": NONE}),
        _tabs(paths={"cases/**": READ, "cases/sealed/old/**": NONE}),
    ),
    "a Read path removed under a Read and write one": (
        _tabs(paths={"cases/**": WRITE, "cases/sealed/**": READ}),
        _tabs(paths={"cases/**": WRITE}),
    ),
    "a path made wider": (_tabs(paths={"cases/a/**": READ}), _tabs(paths={"cases/**": READ})),
    "a record filter dropped": (_tabs(READABLE, where=[OPEN, RECENT]), _tabs(READABLE, where=[OPEN])),
    "every record filter dropped": (_tabs(READABLE, where=[OPEN]), _tabs(READABLE)),
    "a model added with a record filter": (_tabs(), _tabs(READABLE, where=[OPEN])),
    "an MCP tool named": (_tabs(), _tabs(tools={(STORE, "send"): Mode.ASK})),
    "a tool's mode raised": (_tabs(tools={(STORE, "send"): Mode.ASK}), _tabs(tools={(STORE, "send"): Mode.ALLOW})),
    "a denied tool of Invana's own no longer named": (_tabs(tools={(None, "read_file"): Mode.DENY}), _tabs()),
}


@pytest.mark.parametrize("name", WIDENINGS)
def test_a_widening_shows_more_and_its_opposite_does_not(name: str) -> None:
    less, more = WIDENINGS[name]
    assert shows_more(less, more, PUBLISHED)
    assert not shows_more(more, less, PUBLISHED)
    assert not shows_more(more, more, PUBLISHED)


def test_rows_rewritten_to_the_same_result_or_a_filter_changed() -> None:
    both = _tabs(READABLE, {"M.T.f": HIDDEN, "M.T.g": HIDDEN, "M.Sub": HIDDEN})
    assert not shows_more(_tabs(READABLE, {"M.T": HIDDEN}), both, PUBLISHED)
    assert not shows_more(_tabs(READABLE, where=[OPEN, RECENT]), _tabs(READABLE, where=[RECENT, OPEN]), PUBLISHED)
    assert shows_more(_tabs(READABLE, where=[OPEN]), _tabs(READABLE, where=[RECENT]), PUBLISHED)
    assert shows_more(None, _tabs(READABLE), PUBLISHED)
    assert not shows_more(None, _tabs(paths={"cases/**": NONE}, tools={(STORE, "send"): Mode.DENY}), PUBLISHED)


def test_paths_agree_with_the_rule_a_run_uses_over_every_short_path() -> None:
    """Random rows, each answer checked against ``matches`` and ``access_of`` on every path up to 6 characters."""
    pick = random.Random(7)
    parts = ["a", "b", "*", "**", "a*", "*b", "?", "?a"]
    every = ["".join(p) for n in range(7) for p in itertools.product("ab/x", repeat=n)]

    def rows() -> list[tuple[str, FileAccess]]:
        globs = {"/".join(pick.choices(parts, k=pick.randint(1, 2))) for _ in range(pick.randint(1, 3))}
        return [(g, pick.choice([NONE, READ, WRITE])) for g in sorted(globs)]

    order, answers = list(FileAccess), set()
    for _ in range(60):
        was, now = rows(), rows()

        def got(path: str, tabs: list[tuple[str, FileAccess]]) -> int:
            return order.index(access_of([(g, a) for g, a in tabs if matches(path, g)]))

        expected = any(got(p, now) > got(p, was) for p in every)
        assert opens_more(was, now) is expected, (was, now)
        answers.add(expected)
    assert answers == {True, False}


def test_a_class_or_rows_too_many_to_walk_count_as_more_and_soon() -> None:
    assert opens_more([("[ab]/**", READ)], [("a/**", READ)])
    was = [(f"**/{c}*{c}/**/x{c}*", READ) for c in "abcdefghijklmnop"]
    began = time.perf_counter()
    assert opens_more([*was, ("**", READ)], was)
    assert time.perf_counter() - began < 5
