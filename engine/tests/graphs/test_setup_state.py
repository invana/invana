"""Setup progress is read off the facts, not off a stored checklist.

docs/for-developers/modules/connect-and-model/spec.md CM8 / CM9. Real Postgres,
no mocks — the whole point of the change is which rows exist.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

# Imported for their side effect on Base.metadata: the conftest's `create_all`
# only builds the tables whose models have been imported by collection time.
from invana.auth.models import User
from invana.datasets.models import Dataset, ImportJob
from invana.graphs.models import Graph, GraphConnection
from invana.graphs.services import derive_setup_state, is_setup_complete, update_setup_section
from invana.skills.models import Skill

CONNECTOR = "invana.graph.connectors.neo4j.connector.Neo4jConnector"


async def _graph(session: AsyncSession, **kwargs) -> Graph:
    user = User(email="owner@example.com", username="owner", password_hash="x", first_name="Owner")
    session.add(user)
    await session.flush()
    row = Graph(slug="atlas", name="Atlas", created_by_id=user.id, setup_state={}, **kwargs)
    session.add(row)
    await session.flush()
    return row


@pytest.mark.asyncio
async def test_a_bare_graph_has_nothing_done(session: AsyncSession):
    graph = await _graph(session)

    state = await derive_setup_state(session, graph)

    assert [s for s, v in state.items() if v["done"]] == []
    ok, missing = await is_setup_complete(session, graph)
    assert not ok
    assert missing == ["graph_info", "instructions"]


@pytest.mark.asyncio
async def test_the_facts_tick_the_steps(session: AsyncSession):
    """A connection, instructions, a skill and a succeeded run — nothing told
    the wizard about any of them."""
    graph = await _graph(session, instructions="Answer only from the graph.")
    session.add(GraphConnection(graph_id=graph.id, uri="bolt://localhost:7687", connector_class=CONNECTOR))
    session.add(Skill(graph_id=graph.id, name="reconcile"))
    dataset = Dataset(graph_id=graph.id, name="flights", storage_uri="file:///tmp/flights")
    session.add(dataset)
    await session.flush()
    session.add(ImportJob(dataset_id=dataset.id, status="succeeded", finished_at=datetime.now(UTC)))
    await session.flush()

    state = await derive_setup_state(session, graph)

    assert all(state[s]["done"] for s in ("graph_info", "instructions", "skills", "datasets"))
    # The timeline needs a moment to draw against, taken from the row itself.
    assert state["graph_info"]["completed_at"] is not None
    assert state["datasets"]["completed_at"] is not None
    ok, missing = await is_setup_complete(session, graph)
    assert ok
    assert missing == []


@pytest.mark.asyncio
async def test_a_run_that_did_not_succeed_does_not_count(session: AsyncSession):
    """Registering files is not bringing data in — only a succeeded run is."""
    graph = await _graph(session)
    dataset = Dataset(graph_id=graph.id, name="flights", storage_uri="file:///tmp/flights")
    session.add(dataset)
    await session.flush()
    session.add(ImportJob(dataset_id=dataset.id, status="failed"))
    await session.flush()

    state = await derive_setup_state(session, graph)

    assert state["datasets"]["done"] is False


@pytest.mark.asyncio
async def test_a_skip_is_stored_and_reset_takes_it_back(session: AsyncSession):
    graph = await _graph(session)

    out = await update_setup_section(session, graph=graph, section="skills", action="skip", actor_id=None)
    assert out.setup_state["skills"]["skipped_at"] is not None
    assert out.setup_state["skills"]["done"] is False

    out = await update_setup_section(session, graph=graph, section="skills", action="reset", actor_id=None)
    assert out.setup_state["skills"]["skipped_at"] is None


@pytest.mark.asyncio
async def test_a_required_section_cannot_be_skipped(session: AsyncSession):
    from fastapi import HTTPException

    graph = await _graph(session)

    with pytest.raises(HTTPException) as excinfo:
        await update_setup_section(session, graph=graph, section="instructions", action="skip", actor_id=None)
    assert excinfo.value.status_code == 409
