"""The lens as the connector sees it — one translation, in one place.

A connector knows nothing of addresses, worlds, guardrails or layers. It is
handed the types it may read, the properties each one keeps, and a predicate
over the rest
([the connector contract](docs/for-developers/modules/graph-connectors/features/the-connector-contract.md)).
This module is the only place that turns the one into the other
([GV32](docs/for-developers/modules/govern/spec.md)).

It lives in ``apps.govern`` because it needs both halves and neither of the
other two homes works: in the connector, every integration would reimplement the
grammar and each would be a place enforcement could fail **open**; in the
runtime, the grammar would sit two bands from the rules it implements.

Two of the three grains of [govern § 2](docs/for-developers/modules/govern/spec.md)
are carried out here — **property**, as the exclusion a projection is rewritten
to, and **records**, as the predicate composed into the query. The third,
**type**, is the allow-list. Nothing is a filter over what came back.
"""

from __future__ import annotations

from typing import Any

from invana.apps.govern.addressing import Layer
from invana.apps.govern.rules import Effective, Verdict
from invana.apps.modeller.models import GraphVersion
from invana.graph.types.filter_types import FilterOp
from invana.graph.types.filters import FilterExpression, FilterGroup
from invana.graph.types.lens import QueryLens, TypeBound


def model_address(*, model_name: str, version_label: str | None) -> str:
    """``graph_data/model/AirRoutes@1.0.1`` — the one identifier for a version.

    Built here as well as in the catalogue's listing so a run is checked at
    exactly the string a rule was written against; a second spelling of an
    address is a second participant ([GV4]).
    """
    label = f"{model_name}@{version_label}" if version_label else model_name
    return f"{Layer.graph_data.value}/model/{label}"


def build_query_lens(effective: Effective, *, version: GraphVersion, verdict: Verdict) -> QueryLens:
    """What this lens lets a query on ``version`` read.

    ``verdict`` is the decision already taken about the version's address, so
    the check and the compilation cannot disagree about which rules matched.

    **A lens that narrows nothing returns an empty one**, and the query then
    executes byte-identical ([GV7]). That is not an optimisation: a rewritten
    query on an ungoverned Graph would change what every existing run does, and
    *nothing was narrowed* has to be visible as two equal digests.
    """
    excluded = frozenset(verdict.properties_excluded)
    slices = _predicates(verdict.select, axes=version.axes or {})
    narrows = bool(excluded or slices) or Layer.graph_data in effective.closed_layers

    if not narrows:
        return QueryLens()

    declared = _declared_properties(version)
    bounds = {
        type_name: TypeBound(
            type_name=type_name,
            declared=frozenset(properties),
            excluded=excluded & frozenset(properties),
            # A type that does not carry the axis is not *on* the axis, so it is
            # left unsliced rather than predicated on a property it lacks — which
            # would return nothing and read as an empty world.
            predicates=_group([c for prop, c in slices if prop in properties]),
        )
        for type_name, properties in declared.items()
    }
    # Closing `graph_data` is what picking four models out of six means ([GV23]):
    # only what the lens names is in view, and this run is grounded on one
    # version, so its types are the whole of what it may read.
    allowed = frozenset(declared) if Layer.graph_data in effective.closed_layers else None
    return QueryLens(bounds=bounds, allowed_types=allowed)


def _declared_properties(version: GraphVersion) -> dict[str, tuple[str, ...]]:
    """Every node and edge type of this version, with the properties it maps.

    Relationships are bound like node types because a connector narrows both —
    an excluded property on an edge is as absent from this world as one on a
    node, and a lens that reached only nodes would be a bound with a hole in it.
    """
    out: dict[str, tuple[str, ...]] = {}
    for definition in (*version.node_types, *version.edge_types):
        out[definition.name] = tuple(
            mapping.property_key.name for mapping in definition.property_mappings if mapping.property_key is not None
        )
    return out


def _predicates(select: dict[str, Any], *, axes: dict[str, Any]) -> list[tuple[str, FilterExpression]]:
    """The slice, as conditions on the properties the **model** declared.

    The model states which property carries valid time and which carries
    geography ([DM6](docs/for-developers/modules/connect-and-model/features/domain-models.md)),
    so that declaration is what a slice compiles against. A rule restating the
    axis is read as documentation, never as a second source of truth — a slice
    that could name its own property would be a query, and the product has one
    place to write a query ([GV14]).

    An axis the version never declared yields nothing: it is refused at save
    ([validate.py]), and a lens written before the model lost the axis must
    narrow nothing rather than narrow something else.
    """
    out: list[tuple[str, FilterExpression]] = []

    time = select.get("time") or {}
    time_property = (axes.get("time") or {}).get("property")
    if time_property:
        if time.get("from"):
            out.append((time_property, FilterExpression(property=time_property, op=FilterOp.GTE, value=time["from"])))
        if time.get("to"):
            out.append((time_property, FilterExpression(property=time_property, op=FilterOp.LTE, value=time["to"])))

    geo = select.get("geo") or {}
    geo_property = (axes.get("geo") or {}).get("property")
    if geo_property and geo.get("in"):
        out.append((geo_property, FilterExpression(property=geo_property, op=FilterOp.IN, value=list(geo["in"]))))

    declared_dims = set(axes.get("dims") or ())
    for name, values in (select.get("dims") or {}).items():
        if name in declared_dims and values:
            out.append((name, FilterExpression(property=name, op=FilterOp.IN, value=list(values))))

    return out


def _group(conditions: list[FilterExpression]) -> FilterGroup | None:
    """The conditions as one ``AND`` group — a slice is an intersection ([GV6])."""
    return FilterGroup(conditions=list(conditions)) if conditions else None
