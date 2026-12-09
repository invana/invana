"""A World's neighbourhood: a seed, and every node within a few hops of it over the edge types it names.

Whether a node is inside depends on a path, not on its own properties, so the
World stores the rule, never the members: the seed type and the edge types by
lineage key, so a rename keeps it. A read finds the members once, in the
database, and every query of that read keeps to them (``scope.py``)::

    stored = check_neighbourhood(rule, lens)            # its stored form, or WorldInvalid with the reason
    shown = neighbourhood_out(stored, models)           # by names again, for a World's summary
    found, broken = resolved(stored, lens)              # in database names, and what a publish took away
"""

import uuid
from typing import Any, Literal

from pydantic import BaseModel

from invana.backend.connectors.sources.graph.base import Neighbourhood, ScopeRule
from invana.backend.ontology.errors import WorldInvalid
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape
from invana.backend.ontology.scope.conditions import CONDITION, Condition, check_condition, compiled, read_properties

CAP = 5_000  # members a read may hold
MAX_HOPS = {"out": 5, "in": 5, "both": 2}  # one way the reach grows along a chain; both ways it fans out


class Seed(BaseModel):
    """The node or nodes a neighbourhood grows from: a node type, as ``Model.type``, and the condition they hold."""

    type: str
    where: Condition | None = None  # none: every node of the type


class NeighbourhoodIn(BaseModel):
    """A neighbourhood: the seed, how many steps, which way, and the edge types (``Model.edge``) a step may take."""

    seed: Seed
    hops: int = 1
    direction: Literal["out", "in", "both"] = "both"
    via: list[str]


Models = list[tuple[Model, Content]]


def _node(models: Models, name: str) -> tuple[Model, NodeTypeShape] | None:
    model, _, type_ = name.partition(".")
    return next(((m, t) for m, c in models if m.name == model for t in c.node_types if t.name == type_), None)


def _edge(models: Models, name: str) -> tuple[Model, EdgeTypeShape] | None:
    model, _, type_ = name.partition(".")
    return next(((m, e) for m, c in models if m.name == model for e in c.edge_types if e.name == type_), None)


def check_neighbourhood(rule: NeighbourhoodIn, lens: Models) -> dict[str, Any]:
    """``rule``'s stored form, or ``WorldInvalid`` naming what does not fit; ``lens`` is what the World shows."""
    seed = _node(lens, rule.seed.type)
    if seed is None:
        raise WorldInvalid(f"The neighbourhood grows from {rule.seed.type}, which this World does not show.")
    if seed[1].abstract:
        raise WorldInvalid(f"{rule.seed.type} is abstract and has no nodes of its own; grow from one of its subtypes.")
    if not 1 <= rule.hops <= MAX_HOPS[rule.direction]:
        raise WorldInvalid(f"A neighbourhood {rule.direction} takes 1 to {MAX_HOPS[rule.direction]} hops.")
    if not rule.via:
        raise WorldInvalid("A neighbourhood names at least one edge type to step along.")
    via = []
    for name in dict.fromkeys(rule.via):
        found = _edge(lens, name)
        if found is None:
            raise WorldInvalid(f"The neighbourhood steps along {name}, which this World does not show.")
        via.append({"model": str(found[0].id), "type": str(found[1].key)})
    if rule.seed.where is not None:
        check_condition(rule.seed.type, seed[1], rule.seed.where)
    return {
        "seed": {
            "model": str(seed[0].id),
            "type": str(seed[1].key),
            "where": rule.seed.where.model_dump(mode="json") if rule.seed.where is not None else None,
        },
        "hops": rule.hops,
        "direction": rule.direction,
        "via": via,
    }


def _by_key(models: Models, model_id: str, key: str) -> tuple[Model, NodeTypeShape | EdgeTypeShape] | None:
    return next(
        (
            (m, t)
            for m, c in models
            if str(m.id) == model_id
            for t in [*c.node_types, *c.edge_types]
            if str(t.key) == key
        ),
        None,
    )


def neighbourhood_out(stored: dict[str, Any], models: Models) -> NeighbourhoodIn | None:
    """``stored`` by names, from the active versions; None once its seed type is gone. An edge type that is gone
    is left out."""
    seed = _by_key(models, stored["seed"]["model"], stored["seed"]["type"])
    if seed is None:
        return None
    via = [found for v in stored["via"] if (found := _by_key(models, v["model"], v["type"])) is not None]
    where = stored["seed"]["where"]
    return NeighbourhoodIn(
        seed=Seed(type=f"{seed[0].name}.{seed[1].name}", where=CONDITION.validate_python(where) if where else None),
        hops=stored["hops"],
        direction=stored["direction"],
        via=[f"{m.name}.{e.name}" for m, e in via],
    )


def resolved(stored: dict[str, Any], lens: Models) -> tuple[Neighbourhood | None, list[str]]:
    """``stored`` in database names, inside what ``lens`` shows; or None, with what is gone: its seed type, an edge
    type or a property its seed condition reads."""
    seed = _by_key(lens, stored["seed"]["model"], stored["seed"]["type"])
    via = [_by_key(lens, v["model"], v["type"]) for v in stored["via"]]
    if seed is None or not isinstance(seed[1], NodeTypeShape):
        return None, ["the neighbourhood's seed type"]
    if any(v is None for v in via):
        return None, ["an edge type of the neighbourhood"]
    name = f"{seed[0].name}.{seed[1].name}"
    where = CONDITION.validate_python(stored["seed"]["where"]) if stored["seed"]["where"] else None
    tree = compiled(where, seed[1]) if where is not None else None
    if where is not None and tree is None:
        held = {p.name for p in seed[1].properties}
        return None, [f"{name}.{p}" for p in sorted(read_properties(where) - held)]
    return (
        Neighbourhood(
            seed=ScopeRule(name=seed[1].db_label, where=[tree] if tree is not None else []),
            via=[e.db_type for _, e in via],  # type: ignore[union-attr]
            direction=stored["direction"],
            hops=stored["hops"],
        ),
        [],
    )


def seed_types(stored: dict[str, Any]) -> tuple[uuid.UUID, uuid.UUID]:
    """The seed's (model id, type key), as a publish's draft check looks for it."""
    return uuid.UUID(stored["seed"]["model"]), uuid.UUID(stored["seed"]["type"])
