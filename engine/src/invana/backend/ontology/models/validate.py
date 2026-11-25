"""Whether a version can be published: every reason it cannot, as data.

An issue names where it is (``airport``, ``airport.code``, ``route``) and why,
so Studio marks the row and an assistant can fix it without parsing prose::

    issues = validate_content(content)
    if issues: raise VersionInvalid("; ".join(i.message for i in issues))
"""

from collections import Counter

from pydantic import BaseModel

from invana.backend.ontology.models.base import Content, IndexChoice, NodeTypeShape, Property, Range, is_provenance
from invana.backend.ontology.models.hierarchy import EffectiveType, effective, in_cycle


class Issue(BaseModel):
    """One reason a version cannot be published."""

    code: str  # type.*, extends.*, property.* (property.reserved: an _inv_ key), edge.bad_end
    where: str  # type, or type.property
    message: str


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


def validate_content(content: Content) -> list[Issue]:
    """Every issue that stops ``content`` from being published; empty when it is valid."""
    issues: list[Issue] = []
    types = effective(content)
    for node_type in content.node_types:
        resolved = types[node_type.key]
        issues += _extends(content, node_type)
        issues += _keys(resolved)
        issues += _redefined(resolved)
        issues += _properties(node_type.name, node_type.properties)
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
