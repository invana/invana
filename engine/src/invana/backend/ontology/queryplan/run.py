"""Run or explain a QueryPlan: validate, compile, run, guard, record.

Every run is recorded, refused and failed ones too; ``run_plan`` commits the
record before it raises, so the log keeps runs that never reached the database::

    result = await run_plan(session, graph, connector, plan, caller=Caller(kind="user", id=user_id))
    explained = await explain_plan(session, graph, connector, plan)
"""

import time
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.sources.graph.base import CompiledQuery, ExplainPlan, GraphConnector, Subgraph
from invana.backend.core.errors import InvanaError
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import plan_invalid
from invana.backend.ontology.models.base import Property
from invana.backend.ontology.queryplan.compilers import compile_match
from invana.backend.ontology.queryplan.ir import QueryPlan
from invana.backend.ontology.queryplan.log import Caller, RunStatus, record_run
from invana.backend.ontology.queryplan.validator import Resolved, validate
from invana.backend.ontology.scope.guardrails import GuardrailRule

MASK = "•••"


class PlanNode(BaseModel):
    """A node in a plan's result, by its type's model name."""

    id: str
    type: str  # Model.type
    properties: dict[str, Any]  # by model name; only what the type declares


class PlanEdge(BaseModel):
    """An edge in a plan's result."""

    id: str
    type: str  # Model.edge, or a relationship stitch's name
    source: str
    target: str
    properties: dict[str, Any]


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


def _named(raw: dict[str, Any], owner: str, props: list[Property], resolved: Resolved) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for p in props:
        if p.db_key not in raw:
            continue
        rule = resolved.guarded.rule(owner, p.name)
        if rule is GuardrailRule.NEVER_LEAVES:
            continue
        out[p.name] = MASK if rule is GuardrailRule.MASKED else raw[p.db_key]
    return out


def _shaped(found: Subgraph, resolved: Resolved) -> tuple[list[PlanNode], list[PlanEdge]]:
    by_label = {shape.db_label: (name, shape) for name, shape in reversed(list(resolved.node_types.items()))}
    nodes = []
    for node in found.nodes:
        typed = next((by_label[label] for label in node.labels if label in by_label), None)
        if typed is not None:
            name, shape = typed
            nodes.append(
                PlanNode(id=node.id, type=name, properties=_named(node.properties, name, shape.properties, resolved))
            )
    edges = []
    for edge in found.edges:
        name, props = resolved.edge_types.get(edge.type, (edge.type, []))
        edges.append(
            PlanEdge(
                id=edge.id,
                type=name,
                source=edge.source,
                target=edge.target,
                properties=_named(edge.properties, name, props, resolved),
            )
        )
    return nodes, edges


async def _compiled(
    session: AsyncSession, graph: Graph, connector: GraphConnector, plan: QueryPlan, caller: Caller | None
) -> tuple[Resolved, CompiledQuery]:
    resolved, issues = await validate(session, graph, plan)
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
    return resolved, compile_match(connector.manifest.protocol, resolved.match)


async def run_plan(
    session: AsyncSession, graph: Graph, connector: GraphConnector, plan: QueryPlan, *, caller: Caller
) -> PlanResult:
    """Run ``plan`` in its World with the guardrails applied, and record the run."""
    resolved, compiled = await _compiled(session, graph, connector, plan, caller)
    world_id = resolved.world.id if resolved.world else None
    started = time.perf_counter()
    try:
        found = await connector.run_compiled(compiled)
    except InvanaError as error:
        took = (time.perf_counter() - started) * 1000
        await record_run(
            session,
            graph,
            plan,
            world_id=world_id,
            caller=caller,
            protocol=compiled.protocol,
            status=RunStatus.FAILED,
            error_code=error.code,
            took_ms=took,
        )
        await session.commit()
        raise
    took = (time.perf_counter() - started) * 1000
    nodes, edges = _shaped(found, resolved)
    run = await record_run(
        session,
        graph,
        plan,
        world_id=world_id,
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


async def explain_plan(session: AsyncSession, graph: Graph, connector: GraphConnector, plan: QueryPlan) -> Explained:
    """``plan``'s compiled query and the database's plan for it; not recorded as a run."""
    _, compiled = await _compiled(session, graph, connector, plan, None)
    return Explained(
        compiled=Compiled(protocol=compiled.protocol, text=compiled.text), plan=await connector.explain(compiled)
    )
