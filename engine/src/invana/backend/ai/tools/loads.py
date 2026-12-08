"""``loads.propose``: the ``load.run`` proposal kind, a load of one dataset into one type, previewed when proposed and
run as the person when accepted.

The check makes the load as a draft inside a savepoint, previews it (nothing is written) and rolls it back, so the
step carries the mapping and what the load would create, update and refuse, and nothing is kept. Accepting makes the
load again through the functions Loads uses by hand (``create_load``, ``preview_load``, ``run_load``); it is stale when
the active version moved or the dataset changed since the preview::

    result = await call(run, "propose", {"summary": "Load the airports", "steps": [
        {"kind": "load.run", "model": "Air", "type": "airport", "args": {"connection": "lake", "dataset": "a.jsonl"}},
    ]})

A load step on a type a ``model.publish`` step of the same proposal brings is previewed once that step is accepted
(``after_publish``). An edge type's load waits for the loads of its ends' types in the same proposal.
"""

import uuid
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.ai.proposals import Planned, ProposalStep, Proposing, Stale, StepState, Written
from invana.backend.ai.tools.registry import kind, skill
from invana.backend.connectors.connections import Connection
from invana.backend.core.errors import InvanaError, ValidationFailed
from invana.backend.graphdata.check import Mapping
from invana.backend.graphdata.loads import Load, TypeKind
from invana.backend.graphdata.run import Acting, LoadPreview, create_load, into, preview_load, run_load
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, EdgeTypeShape, NodeTypeShape
from invana.backend.ontology.models.store import active_version, draft_version, get_model, version_view

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context

LOADS_PROPOSE = skill("loads.propose", "Propose loads")

REFUSALS_SHOWN = 3  # refusals a step's preview keeps


class LoadIn(BaseModel):
    """What a load step reads and how its columns map; the mapping is suggested by column name when left out."""

    model_config = ConfigDict(extra="forbid")

    connection: str = Field(description="The connection's name, as find_datasets lists it.")
    dataset: str = Field(description="The dataset's name, latest or an earlier version's.")
    mapping: Mapping | None = None


class _Rollback(Exception):
    """Ends the savepoint a preview runs in, so the draft load it made is not kept."""


def _summary(preview: LoadPreview) -> dict[str, Any]:
    return {
        "rows": preview.rows,
        "created": preview.created,
        "updated": preview.updated,
        "unchanged": preview.unchanged,
        "refused": preview.refused,
        "refusals": [
            {"row": r.row, "property": r.property, "message": r.message} for r in preview.refusals[:REFUSALS_SHOWN]
        ],
    }


def _unkeyed(load: Load, content: Content) -> str | None:
    """Why the mapping names no record: a node type's key, or an edge type's ends, mapped to no column."""
    target = into(content, load.type_key).target
    mapping = Mapping.model_validate(load.mapping)
    if target.kind is TypeKind.EDGE:
        return None if mapping.source and mapping.target else f"No columns for {target.name}'s ends (source, target)."
    assert target.key is not None
    return None if target.key.name in mapping.columns.values() else f"No column for the key {target.key.name}."


async def previewed(
    acting: Acting, graph: Graph, model: str, type_name: str, args: LoadIn
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Preview a load of ``args`` into ``model.type_name`` without keeping it: what the step's ``base`` keeps (the
    version, the columns and the preview), its mapping, and its issues."""
    found: dict[str, Any] = {}
    try:
        async with acting.session.begin_nested():
            load = await create_load(
                acting, graph, model=model, type=type_name, source=(args.connection, args.dataset), mapping=args.mapping
            )
            preview = await preview_load(acting, load)
            assert isinstance(preview, LoadPreview)
            active = await active_version(acting.session, await get_model(acting.session, graph, model))
            assert active is not None
            unkeyed = _unkeyed(load, await version_view(acting.session, active))
            found = {
                "base": {
                    "version": str(load.version_id),
                    "read_as": load.read_as,
                    "columns": load.columns,
                    "preview": _summary(preview),
                },
                "mapping": load.mapping,
                "issues": [unkeyed] if unkeyed else [],
            }
            raise _Rollback
    except _Rollback:
        return found["base"], found["mapping"], found["issues"]
    except InvanaError as error:
        return {}, args.mapping.model_dump(mode="json") if args.mapping else {}, [error.detail]


async def _source(session: AsyncSession, p: Proposing, w: Written) -> Connection:
    assert isinstance(w.args, LoadIn)
    found = await session.scalar(
        select(Connection).where(Connection.owner_id == p.principal.user_id, Connection.name == w.args.connection)
    )
    if found is None:
        raise ValidationFailed(
            f"Step {w.i}: you have no connection named {w.args.connection}; find_datasets lists them."
        )
    return found


def _ends(content: Content, type_name: str) -> list[str]:
    """The node types an edge type ``type_name`` joins; none for a node type or a type ``content`` lacks."""
    edge = next((e for e in content.edge_types if e.name == type_name), None)
    if not isinstance(edge, EdgeTypeShape):
        return []
    names = {n.key: n.name for n in content.node_types if isinstance(n, NodeTypeShape)}
    return [names[k] for k in (edge.source_key, edge.target_key) if k in names]


def _proposed_ends(p: Proposing, model: str, type_name: str) -> list[str]:
    """The node types a new edge type ``type_name`` joins, from the ``edge_type.add`` step of this proposal that
    makes it; none when no step does."""
    for plan in p.planned:
        if plan.kind == "edge_type.add" and plan.target.get("model") == model and plan.target.get("type") == type_name:
            return [plan.args["source"], plan.args["target"]]
    return []


async def check_load(p: Proposing, written: list[Written]) -> None:
    """Preview each load step and add it to the proposal; a step on a type a publish step of this proposal brings
    waits for it, and an edge type's load for the loads of its ends' types, an edge type this proposal adds too."""
    assert p.graph is not None and p.pool is not None and p.settings is not None  # a load kind needs the Graph
    acting = Acting(p.session, p.pool, p.principal, p.settings, p.record)
    publishes = {plan.target.get("model"): n for n, plan in enumerate(p.planned, 1) if plan.kind == "model.publish"}
    first = len(p.planned) + 1
    loads: list[tuple[Planned, str, list[str]]] = []
    for w in written:
        assert isinstance(w.args, LoadIn)
        if not w.step.model or not w.step.type:
            raise ValidationFailed(f"Step {w.i} (load.run) needs the model and the type it loads.")
        model = await get_model(p.session, p.graph, w.step.model)
        connection = await _source(p.session, p, w)
        target = {
            "model": model.name,
            "model_id": str(model.id),
            "type": w.step.type,
            "connection": connection.name,
            "connection_id": str(connection.id),
            "dataset": w.args.dataset,
        }
        plan = Planned("load.run", target, w.args.model_dump(mode="json", exclude_none=True))
        draft = await draft_version(p.session, model)
        active = await active_version(p.session, model)
        content = await version_view(p.session, draft or active) if (draft or active) else Content()
        if model.name in publishes:
            plan.after.add(publishes[model.name])
            plan.base["pending"] = True
            plan.issues.append(f"Previewed after {model.name} is published.")
        else:
            plan.base, plan.args["mapping"], plan.issues = await previewed(
                acting, p.graph, model.name, w.step.type, w.args
            )
        ends = _ends(content, w.step.type) or _proposed_ends(p, model.name, w.step.type)  # a new one: its step's
        loads.append((plan, model.name, ends))
    loads.sort(key=lambda found: bool(found[2]))  # node loads first, each edge load after its ends' loads
    for plan, model_name, ends in loads:
        plan.after |= {
            first + i for i, (other, m, _) in enumerate(loads) if m == model_name and other.target["type"] in ends
        }
        p.planned.append(plan)


async def after_publish(
    session: AsyncSession, ctx: Context, published: ProposalStep, steps: list[ProposalStep]
) -> None:
    """Preview the open load steps that waited for ``published``, now that their types are active."""
    assert ctx.graph is not None
    acting = Acting(session, ctx.pool, ctx.principal, ctx.settings, ctx.record)
    for step in steps:
        waiting = step.base.get("pending") and published.n in step.base.get("after", [])
        if step.kind != "load.run" or step.state is not StepState.OPEN or not waiting:
            continue
        found, mapping, issues = await previewed(
            acting, ctx.graph, step.target["model"], step.target["type"], LoadIn.model_validate(step.args)
        )
        step.base = {"after": step.base.get("after", []), "issues": issues} | found
        step.args = step.args | {"mapping": mapping}


async def accept_load(
    session: AsyncSession, ctx: Context, step: ProposalStep, steps: list[ProposalStep]
) -> dict[str, Any]:
    """Make the load again, check it reads what was previewed, and run it as the person; what it made, or ``Stale``."""
    assert ctx.graph is not None
    for n in step.base.get("after", []):
        needed = next(s for s in steps if s.n == n)
        if needed.state in (StepState.REJECTED, StepState.STALE):
            raise Stale(f"Step {n}, which it needs, was {needed.state.value}.")
    if step.base.get("pending") or "version" not in step.base:
        raise Stale("It was never previewed, so there is nothing seen to run.")
    connection = await session.get(Connection, uuid.UUID(step.target["connection_id"]))
    if connection is None or connection.owner_id != ctx.principal.user_id:
        raise Stale(f"The connection {step.target['connection']} is gone.")
    acting = Acting(session, ctx.pool, ctx.principal, ctx.settings, ctx.record)
    args = LoadIn.model_validate(step.args)
    model, type_name = step.target["model"], step.target["type"]
    load = await create_load(
        acting, ctx.graph, model=model, type=type_name, source=(connection.name, args.dataset), mapping=args.mapping
    )
    if str(load.version_id) != step.base["version"]:
        raise Stale(f"{model} was published since this was proposed.")
    preview = await preview_load(acting, load)
    assert isinstance(preview, LoadPreview)
    if load.read_as != step.base.get("read_as") or load.columns != step.base.get("columns"):
        raise Stale("The dataset changed since this was proposed.")
    if preview.rows != step.base.get("preview", {}).get("rows"):
        raise Stale("The dataset changed since this was proposed.")
    load = await run_load(acting, load)
    return {"load": str(load.id), "rows": preview.rows}


kind(
    "load.run",
    LOADS_PROPOSE,
    LoadIn,
    "{connection, dataset, mapping?: {columns: {column: property or null}, source?, target?}}, with the model and "
    "type it loads; one step a type, node types before the edge types that join them",
    check_load,
    accept_load,
    graph=True,
)
