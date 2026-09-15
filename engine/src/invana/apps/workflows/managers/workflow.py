"""Workflow library rules — seeding, and who carries each entry.

Seeded YAML still lives in the repo; the table exists so a **promoted** plan has
somewhere to go, and *used by* is a query rather than a scan of every envelope.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.models import Agent
from invana.apps.agents.querysets import AgentQuerySet
from invana.apps.agents.registry import TEMPLATES
from invana.apps.workflows.models import Workflow, WorkflowSource
from invana.apps.workflows.querysets import WorkflowQuerySet


class WorkflowManager:
    querysets = WorkflowQuerySet()
    agents = AgentQuerySet()

    async def list_for_graph(self, session: AsyncSession, *, graph_id: str) -> list[Workflow]:
        return await self.querysets.list_for_graph(session, graph_id=graph_id)

    async def get(self, session: AsyncSession, workflow_id: str) -> Workflow | None:
        return await self.querysets.get(session, workflow_id)

    async def ensure_seeded(self, session: AsyncSession, *, graph_id: str) -> None:
        """Load the registry's templates into this graph's library, idempotently."""
        existing = await self.querysets.key_versions(session, graph_id=graph_id)
        for template in TEMPLATES.values():
            if (template.key, template.version) in existing:
                continue
            await self.querysets.add(
                session,
                Workflow(
                    graph_id=graph_id,
                    key=template.key,
                    version=template.version,
                    description=template.description,
                    spec={"steps": [dict(s) for s in template.steps]},
                    intents=list(template.intents),
                    source=WorkflowSource.seeded.value,
                    created_by_kind="system",
                ),
            )

    async def used_by(self, session: AsyncSession, workflow: Workflow) -> list[Agent]:
        """The agents whose envelope lists this workflow.

        An envelope with **no** ``templates`` list permits every template, which
        is what the seeded Explorer relies on — so those agents count too.
        """
        agents = await self.agents.list_active_for_graph(session, graph_id=workflow.graph_id)
        return [
            agent
            for agent in agents
            if (templates := (agent.workflow_spec or {}).get("templates")) is None or workflow.key in templates
        ]
