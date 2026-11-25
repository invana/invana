"""Run or explain a QueryPlan: validate, compile, run, guard, record.

Every run is recorded, refused and failed ones too; ``run_plan`` commits the
record before it raises, with its id as the error's ``run_id``, so the log keeps
runs that never reached the database::

    result = await run_plan(session, graph, connector, plan, principal, caller=Caller(kind="user", id=user_id))
    explained = await explain_plan(session, graph, connector, plan, principal)
"""

import asyncio
import time
import uuid
from collections.abc import Awaitable
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import Advice, CompiledQuery, ExplainPlan, ExplainStep
from invana.backend.connectors.sources.graph.tools import RUN_QUERY_PLAN
from invana.backend.connectors.tools import Feature, feature
from invana.backend.core.config import get_settings
from invana.backend.core.errors import InvanaError
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import QueryTimeout, plan_invalid
from invana.backend.ontology.models.base import IndexChoice
from invana.backend.ontology.models.hierarchy import ancestors
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.queryplan.compilers import compile_match
from invana.backend.ontology.queryplan.ir import Aggregate, PlanIssue, QueryPlan
from invana.backend.ontology.queryplan.log import Caller, RunStatus, record_run
from invana.backend.ontology.queryplan.validator import Resolved, validate
from invana.backend.ontology.scope.scope import PlanEdge, PlanNode
from invana.backend.ontology.scope.world import DEFAULT_WORLD, World

RUN_QUERY = Feature("run_query", "Run a query", (RUN_QUERY_PLAN,))
EXPLAIN_QUERY = Feature("explain_query", "Explain a query", (RUN_QUERY_PLAN,))


class Param(BaseModel):
    """One value of the query, and where it came from: the caller's own filters, or the World's Scope."""

    name: str
    value: Any
    source: Literal["filter", "world"]


class Compiled(BaseModel):
    """The query as run, values left as parameters, and what the World added to it."""

    protocol: str
    text: str
    world_lines: list[int] = []  # 1-based lines of text the World's Scope added
    params: list[Param] = []

    @classmethod
    def of(cls, compiled: CompiledQuery) -> Compiled:
        """``compiled`` as shown to the caller."""
        world = set(compiled.world_params)
        return cls(
            protocol=compiled.protocol,
            text=compiled.text,
            world_lines=compiled.world_lines,
            params=[
                Param(name=k, value=v, source="world" if k in world else "filter") for k, v in compiled.params.items()
            ],
        )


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


async def _world_id(session: AsyncSession, graph: Graph, name: str | None) -> uuid.UUID | None:
    """The id of the World ``name`` names, so a refused run counts in it; ``None`` for the default or an unknown one."""
    if name in (None, DEFAULT_WORLD):
        return None
    return await session.scalar(select(World.id).where(World.graph_id == graph.id, World.name == name))


async def refuse(
    session: AsyncSession,
    graph: Graph,
    connector: Guarded,
    source: QueryPlan | Aggregate,
    issues: list[PlanIssue],
    caller: Caller | None,
) -> None:
    """Record the refused run (when there is a ``caller``) and raise the error for ``issues``, with the run's id."""
    refused = plan_invalid(issues[0].code, " ".join(i.message for i in issues))
    if caller is not None:
        plan = source.plan if isinstance(source, Aggregate) else source
        run = await record_run(
            session,
            graph,
            source,
            world_id=await _world_id(session, graph, plan.world),
            caller=caller,
            protocol=connector.manifest.protocol,
            status=RunStatus.REFUSED,
            error_code=issues[0].code,
        )
        await session.commit()
        refused.extra["run_id"] = str(run.id)
    raise refused


async def stop_after[T](read: Awaitable[T]) -> T:
    """``read``, or ``QueryTimeout`` when the database has not answered in ``INVANA_QUERY_TIMEOUT_S`` seconds."""
    seconds = get_settings().query_timeout_s
    try:
        return await asyncio.wait_for(read, seconds)
    except TimeoutError:
        raise QueryTimeout(f"The database did not answer within {seconds} s.") from None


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
        await refuse(session, graph, connector, plan, issues, caller)
    assert resolved is not None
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
        found = await stop_after(connector.within(world_id).run_compiled(compiled))
    except InvanaError as error:
        took = (time.perf_counter() - started) * 1000
        run = await record_run(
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
        error.extra["run_id"] = str(run.id)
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
        compiled=Compiled.of(compiled),
        took_ms=round(took, 2),
        run_id=str(run.id),
    )


@feature(EXPLAIN_QUERY)
async def explain_plan(
    session: AsyncSession, graph: Graph, connector: Guarded, plan: QueryPlan, principal: Principal
) -> Explained:
    """``plan``'s compiled query and the database's plan for it, with index advice; not recorded as a run."""
    resolved, compiled = await _compiled(session, graph, connector, plan, principal, None)
    explained = await connector.explain(compiled)
    explained.advice = await _advice(session, graph, plan, resolved, explained.steps)
    return Explained(compiled=Compiled.of(compiled), plan=explained)


async def _advice(
    session: AsyncSession, graph: Graph, plan: QueryPlan, resolved: Resolved, steps: list[ExplainStep]
) -> list[Advice]:
    """Each filtered property with no key or index declared and no index used on it, on the type declaring it."""
    used = [s.index for s in steps if s.index]
    contents = {m.name: c for m, c in await actives(session, graph)}
    found: dict[tuple[str, str, str], Advice] = {}
    for type_name, where in [(plan.start.type, plan.start.where), *((s.to, s.where) for s in plan.steps)]:
        shape = resolved.node_types[type_name]
        model = type_name.partition(".")[0]
        chain = [shape, *ancestors(contents[model], shape)]
        for f in where:
            prop = next(p for p in shape.properties if p.name == f.property)
            if prop.key or prop.index is not IndexChoice.NONE or any(prop.db_key in u for u in used):
                continue
            declared = [t.name for t in chain if any(p.name == prop.name for p in t.properties)][-1]
            index = "text" if f.op == "contains" else "range"
            found.setdefault((model, declared, prop.name), Advice(model=model, type=declared, property=prop.name,
                                                                  index=index))  # fmt: skip
    return list(found.values())
