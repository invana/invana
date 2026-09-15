"""The task status machine and dependencies (docs/for-developers/modules/work/spec.md), against a real Postgres.

What is worth testing here is the governance, not the CRUD: an agent posts a
result and a human accepts; a dependency blocks and then releases with the
*cause* on the record; a loop is refused by name.
"""

from __future__ import annotations

import pytest

from invana.apps.agents.models import AgentStatus
from invana.apps.work import services
from invana.apps.work.models import Task, TaskStatus
from invana.apps.work.schemas import DependencyCreate, TaskCreate, TaskResultRequest, TaskUpdate
from invana.core.events.models import ActorKind, Event

pytestmark = pytest.mark.asyncio


async def _task(session, graph, user, title: str = "Review suppliers", **kwargs) -> Task:
    payload = TaskCreate(title=title, body="Which suppliers are single-sourced?", **kwargs)
    return await services.create_task(session, graph=graph, payload=payload, actor=user)


class TestAssignment:
    async def test_assigning_to_an_agent_opens_exactly_one_thinking(self, session, graph, user, agent):
        task = await _task(session, graph, user)
        await services.assign(session, graph=graph, task=task, assignee_kind="agent", assignee_id=agent.id, actor=user)
        await session.flush()

        assert task.status == TaskStatus.in_progress.value
        thinkings = list((await session.execute(_select_thinkings(task.id))).scalars().all())
        assert len(thinkings) == 1
        # The trace's spine: the agent acted, and it names the human it acted for.
        assert thinkings[0].on_behalf_of_user_id == user.id
        assert thinkings[0].triggered_by == "task"

    async def test_assigning_to_a_member_does_not_open_a_thinking(self, session, graph, user):
        task = await _task(session, graph, user)
        await services.assign(session, graph=graph, task=task, assignee_kind="user", assignee_id=user.id, actor=user)
        await session.flush()
        assert task.status == TaskStatus.assigned.value
        assert (await session.execute(_select_thinkings(task.id))).scalars().all() == []

    async def test_a_paused_agent_blocks_the_task_instead_of_running_it(self, session, graph, user, agent):
        agent.status = AgentStatus.paused.value
        await session.flush()
        task = await _task(session, graph, user)
        await services.assign(session, graph=graph, task=task, assignee_kind="agent", assignee_id=agent.id, actor=user)
        await session.flush()
        assert task.status == TaskStatus.blocked.value
        assert "paused" in task.blocked_reason


class TestReviewAndAccept:
    async def test_an_agent_posts_a_result_and_a_human_accepts(self, session, graph, user, agent):
        task = await _task(session, graph, user)
        await services.post_result(
            session,
            graph=graph,
            task=task,
            payload=TaskResultRequest(summary="14 suppliers", thinking_ids=[], emitted=[]),
            actor_kind=ActorKind.agent,
            actor_id=agent.id,
            actor_name=agent.name,
            on_behalf_of_user_id=user.id,
        )
        await session.flush()
        # Never `done` — that is the governance seam.
        assert task.status == TaskStatus.review.value

        await services.accept(session, graph=graph, task=task, actor=user)
        await session.flush()
        assert task.status == TaskStatus.done.value
        assert task.closed_at is not None

    async def test_accepting_a_task_that_is_not_in_review_is_a_conflict(self, session, graph, user):
        from fastapi import HTTPException

        task = await _task(session, graph, user)
        with pytest.raises(HTTPException) as caught:
            await services.accept(session, graph=graph, task=task, actor=user)
        assert caught.value.status_code == 409

    async def test_a_rejection_is_a_new_round_not_an_overwrite(self, session, graph, user, agent):
        task = await _task(session, graph, user)
        await services.assign(session, graph=graph, task=task, assignee_kind="agent", assignee_id=agent.id, actor=user)
        await services.post_result(
            session,
            graph=graph,
            task=task,
            payload=TaskResultRequest(summary="first pass"),
            actor_kind=ActorKind.agent,
            actor_id=agent.id,
            on_behalf_of_user_id=user.id,
        )
        await session.flush()
        await services.reject(session, graph=graph, task=task, note="Only Tier 1, please.", actor=user)
        await session.flush()

        assert task.status == TaskStatus.in_progress.value
        assert task.result is None
        # Two thinkings on one task: every round stays on the record.
        assert len((await session.execute(_select_thinkings(task.id))).scalars().all()) == 2

    async def test_a_parent_cannot_post_a_result_while_a_sub_task_is_open(self, session, graph, user):
        from fastapi import HTTPException

        parent = await _task(session, graph, user, title="Parent")
        await session.flush()
        await _task(session, graph, user, title="Child", parent_id=parent.id)
        await session.flush()
        with pytest.raises(HTTPException) as caught:
            await services.post_result(
                session,
                graph=graph,
                task=parent,
                payload=TaskResultRequest(summary="done"),
                actor_kind=ActorKind.user,
                actor_id=user.id,
            )
        assert caught.value.status_code == 409


class TestDependencies:
    async def test_a_dependency_blocks_and_accepting_it_releases_with_the_cause(self, session, graph, user):
        first = await _task(session, graph, user, title="Load data")
        second = await _task(session, graph, user, title="Review data")
        await session.flush()
        await services.assign(session, graph=graph, task=second, assignee_kind="user", assignee_id=user.id, actor=user)
        await services.add_dependency(
            session, graph=graph, task=second, payload=DependencyCreate(depends_on_id=first.id), actor=user
        )
        await session.flush()
        assert second.status == TaskStatus.blocked.value
        assert "Load data" in second.blocked_reason

        await services.post_result(
            session,
            graph=graph,
            task=first,
            payload=TaskResultRequest(summary="loaded"),
            actor_kind=ActorKind.user,
            actor_id=user.id,
        )
        await services.accept(session, graph=graph, task=first, actor=user)
        await session.flush()

        assert second.status == TaskStatus.assigned.value
        assert second.blocked_reason is None
        # The trace answers *why* it started, not just that it did.
        unblock = [
            e for e in (await session.execute(_select_events(second.id))).scalars().all() if e.details.get("cause")
        ]
        assert unblock and unblock[0].details["cause"].startswith("task.done")
        assert unblock[0].parent_event_id is not None

    async def test_a_cycle_is_refused_and_names_the_loop(self, session, graph, user):
        from fastapi import HTTPException

        a = await _task(session, graph, user, title="Alpha")
        b = await _task(session, graph, user, title="Beta")
        await session.flush()
        await services.add_dependency(
            session, graph=graph, task=b, payload=DependencyCreate(depends_on_id=a.id), actor=user
        )
        await session.flush()
        with pytest.raises(HTTPException) as caught:
            await services.add_dependency(
                session, graph=graph, task=a, payload=DependencyCreate(depends_on_id=b.id), actor=user
            )
        assert caught.value.status_code == 422
        assert "Alpha" in caught.value.detail and "Beta" in caught.value.detail

    async def test_a_task_cannot_wait_on_itself(self, session, graph, user):
        from fastapi import HTTPException

        task = await _task(session, graph, user)
        await session.flush()
        with pytest.raises(HTTPException) as caught:
            await services.add_dependency(
                session, graph=graph, task=task, payload=DependencyCreate(depends_on_id=task.id), actor=user
            )
        assert caught.value.status_code == 422

    async def test_removing_the_last_dependency_unblocks(self, session, graph, user):
        first = await _task(session, graph, user, title="A")
        second = await _task(session, graph, user, title="B")
        await session.flush()
        await services.add_dependency(
            session, graph=graph, task=second, payload=DependencyCreate(depends_on_id=first.id), actor=user
        )
        await session.flush()
        await services.remove_dependency(session, graph=graph, task=second, depends_on_id=first.id, actor=user)
        await session.flush()
        assert second.status == TaskStatus.open.value


class TestArchivedProject:
    async def test_an_archived_project_freezes_its_tasks(self, session, graph, user):
        from fastapi import HTTPException

        from invana.apps.projects import services as project_services
        from invana.apps.projects.schemas import ProjectCreate, ProjectUpdate

        project = await project_services.create_project(
            session, graph_id=graph.id, payload=ProjectCreate(name="Supply chain"), actor=user
        )
        await session.flush()
        task = await _task(session, graph, user, project_key=project.key)
        await session.flush()
        await project_services.update_project(
            session, project=project, payload=ProjectUpdate(status="archived"), actor=user
        )
        await session.flush()
        with pytest.raises(HTTPException) as caught:
            await services.update_task(
                session, graph=graph, task=task, payload=TaskUpdate(title="new title"), actor=user
            )
        assert caught.value.status_code == 409


def _select_thinkings(task_id: str):
    from sqlalchemy import select

    from invana.thinking.models import Thinking

    return select(Thinking).where(Thinking.task_id == task_id)


def _select_events(task_id: str):
    from sqlalchemy import select

    return select(Event).where(Event.task_id == task_id)
