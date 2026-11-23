"""Whether a version can be published: every reason it cannot, as data.

An issue names where it is (``airport``, ``airport.code``, ``route``) and why,
so Studio marks the row and an assistant can fix it without parsing prose::

    issues = validate_content(content)
    if issues: raise VersionInvalid("; ".join(i.message for i in issues))
"""

from collections import Counter

from pydantic import BaseModel

from invana.backend.ontology.models.base import Content, IndexChoice, Property, PropertyRole, Range


class Issue(BaseModel):
    """One reason a version cannot be published."""

    code: str  # type.no_key, type.many_keys, property.*, edge.bad_end
    where: str  # type, or type.property
    message: str


INDEX_RANGES = {
    IndexChoice.TEXT: {Range.STRING, Range.ENUM},
    IndexChoice.POINT: {Range.POINT},
}
ROLE_RANGES = {  # what a World's window (time) and regions (geo) filter
    PropertyRole.TIME: {Range.DATE, Range.DATETIME},
    PropertyRole.GEO: {Range.STRING, Range.ENUM},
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
        if p.range is Range.ENUM and not p.values:
            issues.append(Issue(code="property.bad_enum", where=where, message=f"{where} is an enum with no values."))
        roles = ROLE_RANGES.get(p.role)
        if roles is not None and p.range not in roles:
            issues.append(
                Issue(
                    code="property.bad_role",
                    where=where,
                    message=f"A {p.role.value} role does not fit {where}, a {p.range.value}.",
                )
            )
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


def validate_content(content: Content) -> list[Issue]:
    """Every issue that stops ``content`` from being published; empty when it is valid."""
    issues: list[Issue] = []
    for node_type in content.node_types:
        keys = [p for p in node_type.properties if p.key]
        if not keys:
            issues.append(
                Issue(code="type.no_key", where=node_type.name, message=f"{node_type.name} has no key property.")
            )
        elif len(keys) > 1:
            names = ", ".join(p.name for p in keys)
            issues.append(
                Issue(
                    code="type.many_keys",
                    where=node_type.name,
                    message=f"{node_type.name} has more than one key ({names}).",
                )
            )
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
