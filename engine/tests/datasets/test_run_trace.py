"""An import run is a thinking (bring-data-in/spec.md BD7).

What matters here is that the trace is *the same* one an answer gets: a thought,
a thinking with a workflow key, and four steps that move through the same
statuses — so Studio grows no second run UI (BD8).
"""

import uuid

import pytest
import pytest_asyncio

from invana.apps.datasets.run import STEPS, WORKFLOW_KEY, open_run_trace
from invana.apps.graphs.models import Graph
from invana.core.auth.models import User
from invana.thinking.models import StepStatus, ThinkingStatus


@pytest_asyncio.fixture
async def graph_id(session):
    user = User(
        username=f"owner{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@invana.test",
        password_hash="x",
        first_name="Owner",
    )
    session.add(user)
    await session.flush()
    graph = Graph(name="finance", slug=f"finance-{uuid.uuid4().hex[:6]}", created_by_id=user.id)
    session.add(graph)
    await session.flush()
    return graph.id


@pytest.mark.asyncio
class TestRunTrace:
    async def test_a_run_opens_a_thinking_with_four_steps(self, session, graph_id):
        trace = await open_run_trace(
            session,
            graph_id=graph_id,
            dataset_name="news-tv",
            model_name="NewsArticles",
            source="file:///drop/news-tv",
            actor_id=None,
        )

        assert trace.thinking.workflow_key == WORKFLOW_KEY
        assert [key for key, _ in STEPS] == ["validate_records", "write_graph", "stitch", "snapshot_model"]
        assert all(step.status == StepStatus.queued.value for step in trace._steps.values())

    async def test_a_failure_blames_the_running_step_and_stops_the_rest(self, session, graph_id):
        trace = await open_run_trace(
            session,
            graph_id=graph_id,
            dataset_name="news-tv",
            model_name="NewsArticles",
            source="file:///drop/news-tv",
            actor_id=None,
        )
        trace.start("validate_records")
        trace.finish("validate_records", detail="against NewsArticles@v3")
        trace.start("write_graph")

        assert trace.running_task() == "write_graph"
        trace.fail("write_graph", "the database refused the write")
        trace.stop_remaining()
        trace.failed("the database refused the write")

        assert trace._steps["write_graph"].status == StepStatus.failed.value
        # Nothing that never ran is left claiming it is queued.
        assert trace._steps["stitch"].status == StepStatus.stopped.value
        assert trace.thinking.status == ThinkingStatus.failed.value
