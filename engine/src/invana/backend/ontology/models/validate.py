"""Whether a version can be published: every reason it cannot, as data.

An issue names where it is (``airport``, ``airport.code``, ``route``) and why,
so Studio marks the row and an assistant can fix it without parsing prose::

    issues = validate_content(content)
    if issues: raise VersionInvalid("; ".join(i.message for i in issues))
"""

from collections import Counter
from typing import Literal

from pydantic import BaseModel, computed_field

from invana.backend.ontology.models.base import (
    Content,
    Geo,
    IndexChoice,
    NodeTypeShape,
    Property,
    Range,
    is_provenance,
)
from invana.backend.ontology.models.hierarchy import EffectiveType, effective, in_cycle

CheckCode = Literal[
    "names.unique",
    "edges.ends",
    "types.key",
    "types.shape",
    "stitches.ends",
    "worlds.reads",
    "ranges.fit",
    "rules.hold",
]
"""The checks a draft goes through before publishing, in the order the draft check lists them."""


def issue_check(code: str) -> CheckCode:
    """The check an issue's ``code`` belongs to."""
    if code == "property.duplicate":
        return "names.unique"
    if code == "edge.bad_end":
        return "edges.ends"
    if code in ("type.no_key", "type.many_keys"):
        return "types.key"
    return "types.shape"


class Issue(BaseModel):
    """One reason a version cannot be published."""

    code: str  # type.*, extends.*, property.* (property.reserved: an _inv_ key), geo.*, edge.bad_end
    where: str  # type, or type.property
    message: str

    @computed_field  # type: ignore[prop-decorator]
    @property
    def check(self) -> CheckCode:
        """The check this issue fails."""
        return issue_check(self.code)


INDEX_RANGES = {
    IndexChoice.TEXT: {Range.STRING, Range.ENUM},
    IndexChoice.POINT: {Range.POINT},
}


def _properties(owner: str, properties: list[Property]) -> list[Issue]:
    issues: list[Issue] = []
    for name, count in Counter(p.name for p in properties).items():
        if count > 1:
            issues.append(
                Issue(code="property.duplicate", where=f"{owner}.{name}", message=f"{owner} has {name} twice.")
            )
    for p in properties:
        where = f"{owner}.{p.name}"
        if is_provenance(p.db_key):
            issues.append(
                Issue(
                    code="property.reserved",
                    where=where,
                    message=f"{where} is stored under {p.db_key}; keys starting _inv_ hold provenance.",
                )
            )
        if p.range is Range.ENUM and not p.values:
            issues.append(Issue(code="property.bad_enum", where=where, message=f"{where} is an enum with no values."))
        allowed = INDEX_RANGES.get(p.index)
        if allowed is not None and p.range not in allowed:
            issues.append(
                Issue(
                    code="property.bad_index",
                    where=where,
                    message=f"A {p.index.value} index does not fit {where}, a {p.range.value}.",
                )
            )
    return issues


def _extends(content: Content, t: NodeTypeShape) -> list[Issue]:
    """A parent that is missing, or a chain of parents that comes back to the type."""
    if t.extends is None:
        return []
    if content.node_type(t.extends) is None:
        return [Issue(code="extends.missing", where=t.name, message=f"{t.name} extends a type this version lacks.")]
    if in_cycle(content, t):
        return [Issue(code="extends.cycle", where=t.name, message=f"{t.name} extends itself through its parents.")]
    return []


def _keys(t: EffectiveType) -> list[Issue]:
    """One key per type, its own or inherited; an abstract type may have none."""
    name = t.shape.name
    keys = [p for p in t.properties if p.key]
    if not keys and not t.shape.abstract:
        return [Issue(code="type.no_key", where=name, message=f"{name} has no key property.")]
    if len(keys) <= 1:
        return []
    own = [p for p in t.shape.properties if p.key]
    if own and len(own) < len(keys):
        message = f"{name} inherits the key {keys[0].name}; it cannot declare {own[0].name} as another."
    else:
        message = f"{name} has more than one key ({', '.join(p.name for p in keys)})."
    return [Issue(code="type.many_keys", where=name, message=message)]


def _redefined(t: EffectiveType) -> list[Issue]:
    """Own properties an ancestor already declares."""
    inherited = {i.property.name: i.source for i in t.inherited}
    return [
        Issue(
            code="property.inherited",
            where=f"{t.shape.name}.{p.name}",
            message=f"{t.shape.name}.{p.name} is inherited from {inherited[p.name]}; it cannot be declared again.",
        )
        for p in t.shape.properties
        if p.name in inherited
    ]


GEO_RANGES = {Range.FLOAT, Range.INT}
GEO_NAMES = {"lat": ("lat", "latitude"), "lon": ("lon", "lng", "long", "longitude")}  # a suggestion, best first


def suggest_geo(properties: list[Property]) -> Geo | None:
    """A likely ``geo`` among ``properties``: a number named like a latitude and one like a longitude."""
    fits = {p.name for p in properties if p.range in GEO_RANGES and not p.multivalued}
    lat = next((n for n in GEO_NAMES["lat"] if n in fits), None)
    lon = next((n for n in GEO_NAMES["lon"] if n in fits), None)
    return Geo(lat=lat, lon=lon) if lat and lon else None


def _geo(t: EffectiveType) -> list[Issue]:
    """A type's own ``geo``: both properties named, each on the type (own or inherited), one number each."""
    geo, name = t.shape.geo, t.shape.name
    if geo is None:
        return []
    if (geo.lat is None) != (geo.lon is None):
        message = f"{name}'s geo needs both lat and lon, or neither."
        return [Issue(code="geo.half", where=f"{name}.geo", message=message)]
    props = {p.name: p for p in t.properties}
    issues: list[Issue] = []
    for side, prop_name in (("lat", geo.lat), ("lon", geo.lon)):
        if prop_name is None:
            continue
        prop = props.get(prop_name)
        where = f"{name}.geo.{side}"
        if prop is None:
            message = f"{name} has no property {prop_name}."
            issues.append(Issue(code="geo.unknown_property", where=where, message=message))
        elif prop.range not in GEO_RANGES or prop.multivalued:
            message = f"{name}.{prop_name} cannot be its {side}: that takes one float or int value."
            issues.append(Issue(code="geo.bad_range", where=where, message=message))
    return issues


def _shared_labels(content: Content) -> list[Issue]:
    """A database label held by two concrete node types: a node holds one label, its most specific type's."""
    holders: dict[str, list[str]] = {}
    for t in content.node_types:
        if not t.abstract:
            holders.setdefault(t.label or t.name, []).append(t.name)
    return [
        Issue(
            code="type.label_shared",
            where=name,
            message=f"{name} has the label {label}, which {', '.join(n for n in names if n != name)} also has.",
        )
        for label, names in holders.items()
        if len(names) > 1
        for name in names
    ]


def validate_content(content: Content) -> list[Issue]:
    """Every issue that stops ``content`` from being published; empty when it is valid."""
    issues: list[Issue] = []
    types = effective(content)
    for node_type in content.node_types:
        resolved = types[node_type.key]
        issues += _extends(content, node_type)
        issues += _keys(resolved)
        issues += _redefined(resolved)
        issues += _geo(resolved)
        issues += _properties(node_type.name, node_type.properties)
    issues += _shared_labels(content)
    for edge_type in content.edge_types:
        for end in (edge_type.source_key, edge_type.target_key):
            if content.node_type(end) is None:
                issues.append(
                    Issue(
                        code="edge.bad_end",
                        where=edge_type.name,
                        message=f"{edge_type.name} joins a node type this version does not have.",
                    )
                )
        issues += _properties(edge_type.name, edge_type.properties)
    return issues
