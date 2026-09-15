"""The journal — every run in the Graph, newest first (inspect-what-landed.md IW7).

The route functions are called directly against a real store: what is under test
is the ordering, the keyset paging and the Graph boundary, none of which need a
graph database to be true.
"""

import uuid
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
import pytest_asyncio
from fastapi import HTTPException

from invana.apps.datasets.bulk import record_bulk_load
from invana.apps.datasets.models import Dataset, ImportJob
from invana.apps.graphs.models import Graph
from invana.core.auth.models import User
from invana.server.datasets.views import get_run, list_runs


async def _graph(session, name: str) -> Graph:
    user = User(
        username=f"owner{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@invana.test",
        password_hash="x",
        first_name="Owner",
    )
    session.add(user)
    await session.flush()
    graph = Graph(name=name, slug=f"{name}-{uuid.uuid4().hex[:6]}", created_by_id=user.id)
    session.add(graph)
    await session.flush()
    return graph


async def _dataset(session, graph: Graph, name: str) -> Dataset:
    dataset = Dataset(graph_id=graph.id, name=name, storage_uri=f"file:///drop/{name}")
    session.add(dataset)
    await session.flush()
    return dataset


async def _run(session, dataset: Dataset, *, minutes_ago: int, status: str = "succeeded", **kwargs) -> ImportJob:
    job = ImportJob(
        dataset_id=dataset.id,
        status=status,
        created_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
        **kwargs,
    )
    session.add(job)
    await session.flush()
    return job


@pytest_asyncio.fixture
async def journal(session):
    """Two datasets, four runs, one of them in a different Graph."""
    graph = await _graph(session, "finance")
    news = await _dataset(session, graph, "news-tv")
    bars = await _dataset(session, graph, "market-bars")
    await _run(session, news, minutes_ago=30, actor_label="ravi", invocation="invana datasets import --name news-tv")
    await _run(session, bars, minutes_ago=20, status="failed")
    await _run(session, news, minutes_ago=10, status="running")

    other = await _graph(session, "ops")
    stray = await _run(session, await _dataset(session, other, "logs"), minutes_ago=5)
    return graph, news, stray


@pytest.mark.asyncio
class TestJournal:
    async def test_every_run_newest_first_naming_its_dataset(self, session, journal):
        graph, news, _ = journal

        page = await list_runs(
            status=None, dataset_id=None, since=None, limit=50, cursor=None, _=None, graph=graph, session=session
        )

        assert [r.dataset_name for r in page.runs] == ["news-tv", "market-bars", "news-tv"]
        assert page.next_cursor is None
        # A row reads on its own: who ran it, and what it came from.
        assert page.runs[-1].actor_label == "ravi"
        assert page.runs[-1].invocation.startswith("invana datasets import")

    async def test_keyset_paging_repeats_nothing(self, session, journal):
        graph, _, _ = journal

        first = await list_runs(
            status=None, dataset_id=None, since=None, limit=2, cursor=None, _=None, graph=graph, session=session
        )
        second = await list_runs(
            status=None,
            dataset_id=None,
            since=None,
            limit=2,
            cursor=first.next_cursor,
            _=None,
            graph=graph,
            session=session,
        )

        assert first.next_cursor is not None
        assert len(first.runs) == 2 and len(second.runs) == 1
        assert {r.id for r in first.runs}.isdisjoint({r.id for r in second.runs})

    async def test_filters_narrow_to_one_status(self, session, journal):
        graph, _, _ = journal

        page = await list_runs(
            status="failed", dataset_id=None, since=None, limit=50, cursor=None, _=None, graph=graph, session=session
        )

        assert [r.dataset_name for r in page.runs] == ["market-bars"]

    async def test_another_graphs_run_is_not_in_this_journal(self, session, journal):
        graph, _, stray = journal

        page = await list_runs(
            status=None, dataset_id=None, since=None, limit=50, cursor=None, _=None, graph=graph, session=session
        )

        assert stray.id not in {r.id for r in page.runs}
        with pytest.raises(HTTPException) as exc:
            await get_run(run_id=stray.id, _=None, graph=graph, session=session)
        assert exc.value.status_code == HTTPStatus.NOT_FOUND


class _Stats:
    """What `CSVLoader` hands back, at the shape `record_bulk_load` reads."""

    def __init__(self, *, vertices=0, edges=0, errors=None, failed=0):
        self.vertices_created = vertices
        self.edges_created = edges
        self.vertices_failed = failed
        self.edges_failed = 0
        self.vertices_by_label = {"airport": vertices} if vertices else {}
        self.edges_by_label = {"route": edges} if edges else {}
        self.errors = errors or []
        self.duration_seconds = 1.5


@pytest.mark.asyncio
class TestBulkLoad:
    async def test_a_bulk_load_lands_in_the_journal_without_claiming_an_audit(self, session):
        graph = await _graph(session, "routes")

        job = await record_bulk_load(
            session,
            graph_id=graph.id,
            name="air-routes",
            source="file:///datasets/air-routes",
            stats=_Stats(vertices=3_742, edges=57_645),
            actor_label="ravi@laptop (cli)",
            invocation="invana loader ../datasets/air-routes --graph admin/air-routes-graph",
        )

        assert job.kind == "bulk"
        assert job.status == "succeeded"
        assert job.records_processed == 3_742 + 57_645
        # No thinking and no model version: the fast path validated nothing, and
        # a trace here would draw work that never happened.
        assert job.thinking_id is None and job.model_version_id is None
        assert job.report == {}
        assert any("no validation, no provenance" in line["message"] for line in job.logs)

        page = await list_runs(
            status=None, dataset_id=None, since=None, limit=50, cursor=None, _=None, graph=graph, session=session
        )
        assert [(r.kind, r.dataset_name) for r in page.runs] == [("bulk", "air-routes")]

    async def test_a_load_that_wrote_nothing_is_a_failure_with_its_reasons(self, session):
        graph = await _graph(session, "routes")

        job = await record_bulk_load(
            session,
            graph_id=graph.id,
            name="air-routes",
            source="file:///datasets/air-routes",
            stats=_Stats(errors=["bad header in airports.csv"] * 3, failed=12),
        )

        assert job.status == "failed"
        assert job.error_count == 3
        # Grouped by reason, like every other rejection in this module (IW2).
        assert job.report["groups"][0]["count"] == 3
