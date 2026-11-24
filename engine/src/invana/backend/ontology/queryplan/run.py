"""Run or explain a QueryPlan: validate, compile, run, guard, record.

Every run is recorded, refused and failed ones too; ``run_plan`` commits the
record before it raises, so the log keeps runs that never reached the database::

    result = await run_plan(session, graph, connector, plan, principal, caller=Caller(kind="user", id=user_id))
    explained = await explain_plan(session, graph, connector, plan, principal)
"""

import time

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import CompiledQuery, ExplainPlan
from invana.backend.connectors.sources.graph.tools import RUN_QUERY_PLAN
from invana.backend.connectors.tools import Feature, feature
from invana.backend.core.errors import InvanaError
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import plan_invalid
from invana.backend.ontology.queryplan.compilers import compile_match
from invana.backend.ontology.queryplan.ir import QueryPlan
from invana.backend.ontology.queryplan.log import Caller, RunStatus, record_run
from invana.backend.ontology.queryplan.validator import Resolved, validate
from invana.backend.ontology.scope.scope import PlanEdge, PlanNode

RUN_QUERY = Feature("run_query", "Run a query", (RUN_QUERY_PLAN,))
EXPLAIN_QUERY = Feature("explain_query", "Explain a query", (RUN_QUERY_PLAN,))


class Compiled(BaseModel):
    """The query as run, values left as parameters."""

    protocol: str
    text: str


class PlanResult(BaseModel):
    """What a plan found, the query it ran as, and the run it was recorded as."""

    nodes: list[PlanNode]
    edges: list[PlanEdge]
    compiled: Compiled
    took_ms: float
    run_id: str


class Explained(BaseModel):
    """A plan's compiled query and the database's plan for it."""

    compiled: Compiled
    plan: ExplainPlan


async def _compiled(
    session: AsyncSession,
    graph: Graph,
    connector: Guarded,
    plan: QueryPlan,
    principal: Principal,
    caller: Caller | None,
) -> tuple[Resolved, CompiledQuery]:
    resolved, issues = await validate(session, graph, plan, principal)
    if resolved is None:
        if caller is not None:
            await record_run(
                session,
                graph,
                plan,
                world_id=None,
                caller=caller,
                protocol=connector.manifest.protocol,
                status=RunStatus.REFUSED,
                error_code=issues[0].code,
            )
            await session.commit()
        raise plan_invalid(issues[0].code, " ".join(i.message for i in issues))
    resolved.match.scope = resolved.scope.scope()
    return resolved, compile_match(connector.manifest.protocol, resolved.match)


@feature(RUN_QUERY)
async def run_plan(
    session: AsyncSession, graph: Graph, connector: Guarded, plan: QueryPlan, principal: Principal, *, caller: Caller
) -> PlanResult:
    """Run ``plan`` in its World with the guardrails applied, and record the run."""
    resolved, compiled = await _compiled(session, graph, connector, plan, principal, caller)
    world = resolved.scope.world
    world_id, world_hash = (world.id if world else None), resolved.scope.hash
    started = time.perf_counter()
    try:
        found = await connector.within(world_id).run_compiled(compiled)
    except InvanaError as error:
        took = (time.perf_counter() - started) * 1000
        await record_run(
            session,
            graph,
            plan,
            world_id=world_id,
            world_hash=world_hash,
            caller=caller,
            protocol=compiled.protocol,
            status=RunStatus.FAILED,
            error_code=error.code,
            took_ms=took,
        )
        await session.commit()
        raise
    took = (time.perf_counter() - started) * 1000
    nodes, edges = resolved.scope.shape(found)
    run = await record_run(
        session,
        graph,
        plan,
        world_id=world_id,
        world_hash=world_hash,
        caller=caller,
        protocol=compiled.protocol,
        status=RunStatus.OK,
        rows=len(nodes) + len(edges),
        took_ms=took,
    )
    return PlanResult(
        nodes=nodes,
        edges=edges,
        compiled=Compiled(protocol=compiled.protocol, text=compiled.text),
        took_ms=round(took, 2),
        run_id=str(run.id),
    )


@feature(EXPLAIN_QUERY)
async def explain_plan(
    session: AsyncSession, graph: Graph, connector: Guarded, plan: QueryPlan, principal: Principal
) -> Explained:
    """``plan``'s compiled query and the database's plan for it; not recorded as a run."""
    _, compiled = await _compiled(session, graph, connector, plan, principal, None)
    return Explained(
        compiled=Compiled(protocol=compiled.protocol, text=compiled.text), plan=await connector.explain(compiled)
    )
