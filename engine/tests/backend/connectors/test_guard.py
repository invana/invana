"""The guard: a role's tools on a real Neo4j, unlabelled methods refused, labels only on the contract, and features
checked before they start.

Runs against Neo4j from the compose ``test`` profile and reads only its schema.
"""

import asyncio
import inspect
import os
import pathlib
from collections.abc import Awaitable, Callable, Iterator
from typing import Any, TypeVar

import pytest

import invana.api
from invana.backend.access.roles import Role
from invana.backend.connectors import tools as tool_module
from invana.backend.connectors.guard import LIFECYCLE, Access, Guarded, UndeclaredTool
from invana.backend.connectors.manifest import Category
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import GraphConnector
from invana.backend.connectors.sources.graph.tools import CHANGE_INDEXES, LIST_INDEXES, PROFILE_DATA, READ_SCHEMA
from invana.backend.connectors.tools import LABEL, Feature, feature, tool_of
from invana.backend.core.errors import PermissionDenied

NEO4J = {"uri": os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688"), "password": "testpassword"}
T = TypeVar("T")
HELPERS = {"refuse_repeats", "apply_each"}  # used by implementations, never called from outside


@pytest.fixture
def run() -> Iterator[Callable[[Awaitable[T]], T]]:
    """Run awaitables on one loop, as the driver keeps to the loop it opened on."""
    loop = asyncio.new_event_loop()
    yield loop.run_until_complete
    loop.close()


@pytest.fixture
def neo4j(run: Callable[[Awaitable[None]], None]) -> Iterator[GraphConnector]:
    connector = connector_registry.get("neo4j").connector().from_values(NEO4J)
    run(connector.open())
    yield connector
    run(connector.close())


@pytest.fixture
def declared() -> Iterator[None]:
    """Forget the features a test declares, so Used by stays the product's."""
    before = dict(tool_module._features)
    yield
    tool_module._features.clear()
    tool_module._features.update(before)


def _as(connector: GraphConnector, role: Role, stored: dict[str, list[str]] | None = None) -> Guarded:
    return Guarded(connector, Access("test", stored, role))


def test_a_role_calls_its_tools_an_override_keeps_its_label_and_a_raw_query_is_never_a_tool(
    neo4j: GraphConnector, run: Callable[[Awaitable[Any]], Any]
) -> None:
    analyst, admin = _as(neo4j, Role.ANALYST), _as(neo4j, Role.ADMIN)
    switched = _as(neo4j, Role.ANALYST, {PROFILE_DATA.name: ["analyst"]})

    schema = run(analyst.schema())
    with pytest.raises(PermissionDenied, match="Profile the data"):
        run(analyst.profile("Nothing", ()))
    profiled = run(switched.profile("Nothing", ()))
    with pytest.raises(PermissionDenied, match="not a tool"):
        run(admin.run("MATCH (n) RETURN n"))

    assert isinstance(schema.node_labels, list) and profiled == []
    assert tool_of(type(neo4j), "schema") is READ_SCHEMA  # the vendor overrides it without a label


def test_every_contract_method_has_a_tool_and_no_implementation_labels_one() -> None:
    public = {n for n in dir(GraphConnector) if not n.startswith("_") and callable(getattr(GraphConnector, n))}
    untooled = {n for n in public - LIFECYCLE - HELPERS if tool_of(GraphConnector, n) is None}
    graphs = [
        i.connector() for i in connector_registry.items().values() if i.manifest.category is Category.GRAPH_DATABASE
    ]
    relabelled = {
        f"{klass.__name__}.{name}"
        for cls in graphs
        for klass in cls.__mro__[: cls.__mro__.index(GraphConnector)]
        for name, member in vars(klass).items()
        if hasattr(member, LABEL)
    }

    assert graphs and untooled == set() and relabelled == set()


def test_routers_reach_connectors_only_through_the_guard() -> None:
    routers = pathlib.Path(inspect.getfile(invana.api)).parent
    unguarded = [
        p.name for p in routers.rglob("*.py") if "pool.get(" in p.read_text() or ".get(connection)" in p.read_text()
    ]

    assert unguarded == []


def test_a_feature_is_refused_before_it_starts_and_may_call_only_what_it_declares(
    neo4j: GraphConnector, run: Callable[[Awaitable[Any]], Any], declared: None
) -> None:
    started: list[str] = []

    @feature(Feature("test_reindex", "Reindex", (READ_SCHEMA, CHANGE_INDEXES)))
    async def reindex(graph: Guarded) -> None:
        started.append("yes")
        await graph.schema()

    @feature(Feature("test_peek", "Peek", (READ_SCHEMA,)))
    async def peek(graph: Guarded) -> None:
        await graph.profile("Nothing", ())

    with pytest.raises(PermissionDenied, match="Reindex needs Change indexes"):
        run(reindex(_as(neo4j, Role.ANALYST)))
    with pytest.raises(UndeclaredTool):
        run(peek(_as(neo4j, Role.ADMIN)))
    with pytest.raises(TypeError):
        run(reindex(neo4j))

    assert started == []


def test_a_per_run_tool_is_checked_when_the_run_asks_for_it_and_refused_before_then(
    neo4j: GraphConnector, run: Callable[[Awaitable[Any]], Any], declared: None
) -> None:
    tidy = Feature("test_tidy", "Tidy", (READ_SCHEMA,), per_run=(PROFILE_DATA, LIST_INDEXES))
    reached: list[str] = []

    @feature(tidy)
    async def asks_first(graph: Guarded) -> None:
        await graph.schema()
        graph.require(PROFILE_DATA)
        reached.append("asked")
        await graph.profile("Nothing", ())

    @feature(tidy)
    async def never_asks(graph: Guarded) -> None:
        await graph.profile("Nothing", ())

    @feature(tidy)
    async def asks_for_more(graph: Guarded) -> None:
        graph.require(CHANGE_INDEXES)

    run(asks_first(_as(neo4j, Role.MODELLER)))
    with pytest.raises(PermissionDenied, match="Tidy needs Profile the data"):
        run(asks_first(_as(neo4j, Role.ANALYST)))
    with pytest.raises(UndeclaredTool, match="without asking for it first"):
        run(never_asks(_as(neo4j, Role.ADMIN)))
    with pytest.raises(UndeclaredTool, match="without declaring it per run"):
        run(asks_for_more(_as(neo4j, Role.ADMIN)))

    assert reached == ["asked"]  # the analyst was refused before the run went on
