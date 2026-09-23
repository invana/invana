"""A stitch commit is a run, under the Graph's guardrails (graph-ops-as-tasks.md T6a).

The drawer and `invana stitches commit` both open `stitch-commit@1` through
`open_stitch_commit_run`; `commit_stitches` then asks the frozen lens about each
stitch before writing (ST53 — `test_writes.py` holds that half). Real Postgres,
no mocks; nothing here reaches a graph database.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.graphs.models import Graph, GraphConnection
from invana.apps.modeller.models import GraphModel, GraphVersion, ModelLink
from invana.core.errors import ConflictError, PermissionDeniedError
from invana.runtime.models import RunStatus
from invana.runtime.querysets import TaskRunQuerySet
from invana.runtime.services import open_stitch_commit_run

CONNECTOR = "invana.graph.connectors.neo4j.connector.Neo4jConnector"


async def _staged(session: AsyncSession, graph: Graph, *, read_only: bool = False) -> None:
    session.add(
        GraphConnection(graph_id=graph.id, uri="bolt://localhost:7687", connector_class=CONNECTOR, read_only=read_only)
    )
    model = GraphModel(graph_id=graph.id, name="Deals", description="", package_id="deals")
    session.add(model)
    await session.flush()
    version = GraphVersion(model_id=model.id, version="1.0.0", status="active", axes={})
    session.add(version)
    await session.flush()
    session.add(
        ModelLink(
            graph_id=graph.id,
            kind="anchor",
            status="staged",
            source_version_id=version.id,
            source_type="Deal",
            source_property="id",
            target_version_id=version.id,
            target_type="Deal",
            target_property="ref",
        )
    )
    await session.flush()


async def test_a_commit_opens_the_stitch_commit_plan_with_the_guardrails_frozen(
    session: AsyncSession, graph: Graph
) -> None:
    await _staged(session, graph)

    run = await open_stitch_commit_run(session, graph=graph, actor_id=None)

    assert run.status == RunStatus.queued.value
    assert run.workflow_key == "stitch-commit@1"
    assert run.lens_snapshot is not None
    nodes = await TaskRunQuerySet().nodes_of(session, run_id=run.id)
    assert [n.task_key for n in nodes] == ["commit_stitches"]


async def test_nothing_staged_never_starts_a_run(session: AsyncSession, graph: Graph) -> None:
    with pytest.raises(ConflictError) as exc:
        await open_stitch_commit_run(session, graph=graph, actor_id=None)
    assert exc.value.detail["error"] == "nothing_staged"


async def test_a_read_only_connection_is_refused_before_the_run(session: AsyncSession, graph: Graph) -> None:
    await _staged(session, graph, read_only=True)

    with pytest.raises(PermissionDeniedError):
        await open_stitch_commit_run(session, graph=graph, actor_id=None)
