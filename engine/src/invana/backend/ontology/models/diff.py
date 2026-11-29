"""What changed between two versions, by lineage key.

A type is matched by its ``key`` across versions, so a rename reads as a change,
not a removal and an addition; a property is matched by name within its type. A
node type is compared with its inherited properties, so a change to a parent
reads as a change on every subtype too::

    changes = diff(active_content, draft_content)   # [Change(kind="changed", where="airport.opened", ...)]

``edits`` compares two contents as declared, without inheritance: one edit to a draft, as its changes record it.
"""

import uuid
from typing import Literal

from pydantic import BaseModel

from invana.backend.ontology.models.base import Content, EdgeTypeShape, NodeTypeShape, Property, Status
from invana.backend.ontology.models.hierarchy import flatten


class Change(BaseModel):
    """One difference between two versions."""

    kind: Literal["added", "changed", "removed"]
    target: Literal["node_type", "edge_type", "property"]
    key: uuid.UUID  # the type's lineage key
    where: str  # type, or type.property, as named in the newer version when it has it
    before: str | None = None  # a one-line summary
    after: str | None = None


def describe_property(p: Property) -> str:
    """A property in one line: ``date · key · index range · from opened_on``."""
    parts = [p.range.value]
    for flag in ("key", "required", "unique", "multivalued"):
        if getattr(p, flag):
            parts.append(flag)
    if p.index.value != "none":
        parts.append(f"index {p.index.value}")
    if p.property and p.property != p.name:
        parts.append(f"from {p.property}")
    if p.iri:
        parts.append(f"iri {p.iri}")
    return " · ".join(parts + _standing(p))


def _standing(item: Property | NodeTypeShape | EdgeTypeShape) -> list[str]:
    """Status and tags as a summary names them, only when they differ from the default."""
    parts = [item.status.value] if item.status is not Status.APPROVED else []
    return parts + ([f"tags {', '.join(item.tags)}"] if item.tags else [])


def _describe_type(t: NodeTypeShape | EdgeTypeShape, content: Content) -> str:
    if isinstance(t, NodeTypeShape):
        parent = content.node_type(t.extends) if t.extends else None
        head = "abstract" if t.abstract else f"label {t.db_label}"
        if t.geo is not None:
            head += f" · geo {t.geo.lat}, {t.geo.lon}"
        if t.extends:
            head += f" · extends {parent.name if parent else '?'}"
        return " · ".join([head, *_standing(t)])
    source, target = content.node_type(t.source_key), content.node_type(t.target_key)
    ends = f"{source.name if source else '?'} → {target.name if target else '?'}"
    return " · ".join([f"{ends} · type {t.db_type}", *_standing(t)])


def _properties(owner: str, key: uuid.UUID, before: list[Property], after: list[Property]) -> list[Change]:
    old, new = {p.name: p for p in before}, {p.name: p for p in after}
    changes: list[Change] = []
    for name, p in new.items():
        if name not in old:
            added = Change(
                kind="added", target="property", key=key, where=f"{owner}.{name}", after=describe_property(p)
            )
            changes.append(added)
        elif old[name] != p:
            changes.append(
                Change(
                    kind="changed",
                    target="property",
                    key=key,
                    where=f"{owner}.{name}",
                    before=describe_property(old[name]),
                    after=describe_property(p),
                )
            )
    changes += [
        Change(kind="removed", target="property", key=key, where=f"{owner}.{name}", before=describe_property(p))
        for name, p in old.items()
        if name not in new
    ]
    return changes


def _types[T: (NodeTypeShape, EdgeTypeShape)](
    target: Literal["node_type", "edge_type"], old: list[T], new: list[T], a: Content, b: Content
) -> list[Change]:
    before: dict[uuid.UUID, T] = {t.key: t for t in old}
    after: dict[uuid.UUID, T] = {t.key: t for t in new}
    changes: list[Change] = []
    for key, t in after.items():
        was = before.get(key)
        if was is None:
            changes.append(Change(kind="added", target=target, key=key, where=t.name, after=_describe_type(t, b)))
            continue
        head_before, head_after = _describe_type(was, a), _describe_type(t, b)
        renamed = was.name != t.name
        if renamed or head_before != head_after or was.description != t.description:
            changes.append(
                Change(
                    kind="changed",
                    target=target,
                    key=key,
                    where=t.name,
                    before=f"{was.name} · {head_before}" if renamed else head_before,
                    after=f"{t.name} · {head_after}" if renamed else head_after,
                )
            )
        changes += _properties(t.name, key, was.properties, t.properties)
    changes += [
        Change(kind="removed", target=target, key=key, where=t.name, before=_describe_type(t, a))
        for key, t in before.items()
        if key not in after
    ]
    return changes


def diff(a: Content | None, b: Content) -> list[Change]:
    """Every change from ``a`` (none: an empty version) to ``b``, inherited properties counted on each subtype."""
    return edits(flatten(a or Content()), flatten(b))


def edits(a: Content, b: Content) -> list[Change]:
    """Every change from ``a`` to ``b`` as declared: a parent's property changes on the parent alone."""
    return _types("node_type", a.node_types, b.node_types, a, b) + _types("edge_type", a.edge_types, b.edge_types, a, b)
