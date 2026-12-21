"""A stitch's stored count: a recount the database does not answer leaves the last count and its time.

Runs against ``neo4j``: the stitches of the query-plan tests, counted when declared, then counted again through a
neo4j connector pointed at a port nothing listens on.
"""

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.connectors.guard import Access, Guarded
from invana.backend.connectors.registry import connector_registry
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.stitches import recount_stitches
from tests.api.test_ontology import _bearer
from tests.api.test_queryplan import _stitched
from tests.backend.connectors.test_guard import NEO4J
from tests.conftest import Account


def _counts(client: TestClient, graph: str, owner: dict[str, str]) -> dict[str, tuple[Any, Any]]:
    stitches = client.get(f"{graph}/stitches", headers=owner).json()
    return {s["id"]: (s["crossings"], s["counted_at"]) for s in stitches}


def test_a_recount_the_database_does_not_answer_leaves_the_last_count(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    for graph in _stitched(client, owner, "neo4j"):
        counted = _counts(client, graph, owner)
        unreachable = connector_registry.get("neo4j").connector().from_values(NEO4J | {"uri": "bolt://localhost:1"})

        async def recount(name: str, connector: Guarded) -> None:
            async with client.app.state.database.session() as session:
                found = await session.scalar(select(Graph).where(Graph.name == name))
                assert found is not None
                await recount_stitches(session, found, connector)

        assert client.portal is not None
        client.portal.call(recount, graph.rsplit("/", 1)[-1], Guarded(unreachable, Access("test", None)))

        assert any(crossings is not None for crossings, _ in counted.values())
        assert _counts(client, graph, owner) == counted
