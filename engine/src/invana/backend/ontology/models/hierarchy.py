"""Inheritance, resolved in one place: each node type with what it inherits and the labels it matches.

A node type may extend one parent node type of the same version. The data keeps
one label per node, its most specific type, so a read of a parent matches its
subtypes' labels too; every reader takes a type through ``effective()`` rather
than reading the raw rows. A broken chain (a missing parent, a cycle) stops
where it breaks, and validation names it::

    types = effective(content)
    org = types[organization.key]
    org.labels                      # ("Airline", "Publisher"): abstract, so not its own
    types[airline.key].properties   # Organization's name, url, then Airline's iata, hub
    flat = flatten(content)         # each node type carrying its effective properties
    labels(flat)[organization.key]  # labels and lineage need only ``extends``, so they read a flat view too

``effective()`` takes a version as stored; ``flatten()`` once, never twice.
"""

import uuid
from dataclasses import dataclass

from invana.backend.ontology.models.base import Content, Geo, NodeTypeShape, Property


@dataclass(frozen=True)
class Inherited:
    """A property a type has from an ancestor."""

    source: str  # the ancestor's name
    property: Property


@dataclass(frozen=True)
class EffectiveType:
    """A node type with its ancestors, what it inherits, and its subtypes."""

    shape: NodeTypeShape
    ancestors: tuple[NodeTypeShape, ...]  # parent first
    inherited: tuple[Inherited, ...]  # topmost ancestor's first
    descendants: tuple[NodeTypeShape, ...]

    @property
    def geo(self) -> Geo | None:
        """The type's own ``geo``, else its nearest ancestor's."""
        return next((t.geo for t in (self.shape, *self.ancestors) if t.geo is not None), None)

    @property
    def geo_from(self) -> str | None:
        """The ancestor ``geo`` is inherited from; ``None`` when the type declares its own, or has none."""
        if self.shape.geo is not None:
            return None
        return next((a.name for a in self.ancestors if a.geo is not None), None)

    @property
    def properties(self) -> list[Property]:
        """Inherited properties, topmost ancestor's first, then the type's own."""
        return [i.property for i in self.inherited] + list(self.shape.properties)

    @property
    def labels(self) -> tuple[str, ...]:
        """The labels a read of this type matches: its own unless abstract, and every concrete descendant's."""
        concrete = [] if self.shape.abstract else [self.shape.db_label]
        return tuple(concrete + sorted(d.db_label for d in self.descendants if not d.abstract))


def ancestors(content: Content, shape: NodeTypeShape) -> list[NodeTypeShape]:
    """``shape``'s ancestors, parent first; stops at a missing parent or where a cycle comes back round."""
    found: list[NodeTypeShape] = []
    seen = {shape.key}
    key = shape.extends
    while key is not None and key not in seen:
        parent = content.node_type(key)
        if parent is None:
            break
        found.append(parent)
        seen.add(key)
        key = parent.extends
    return found


def tags_of(content: Content, shape: NodeTypeShape) -> set[str]:
    """``shape``'s tags and its ancestors': a parent's tag reaches its subtypes; from ``extends`` alone."""
    return {tag for t in (shape, *ancestors(content, shape)) for tag in t.tags}


def geo_of(content: Content, shape: NodeTypeShape) -> Geo | None:
    """``shape``'s own ``geo``, else its nearest ancestor's; from ``extends`` alone, so a flat view gives the same."""
    return next((t.geo for t in (shape, *ancestors(content, shape)) if t.geo is not None), None)


def in_cycle(content: Content, shape: NodeTypeShape) -> bool:
    """Whether following ``shape``'s parents leads back to ``shape``."""
    seen: set[uuid.UUID] = set()
    key = shape.extends
    while key is not None and key not in seen:
        if key == shape.key:
            return True
        seen.add(key)
        parent = content.node_type(key)
        key = parent.extends if parent else None
    return False


def effective(content: Content) -> dict[uuid.UUID, EffectiveType]:
    """Every node type of ``content``, by key, resolved."""
    chains = {t.key: ancestors(content, t) for t in content.node_types}
    resolved: dict[uuid.UUID, EffectiveType] = {}
    for t in content.node_types:
        chain = chains[t.key]
        inherited = tuple(Inherited(source=a.name, property=p) for a in reversed(chain) for p in a.properties)
        descendants = tuple(d for d in content.node_types if any(a.key == t.key for a in chains[d.key]))
        resolved[t.key] = EffectiveType(shape=t, ancestors=tuple(chain), inherited=inherited, descendants=descendants)
    return resolved


def lineage(content: Content) -> dict[uuid.UUID, tuple[str, ...]]:
    """Each node type's name and its ancestors' names, itself first; from ``extends`` alone."""
    return {t.key: (t.name, *(a.name for a in ancestors(content, t))) for t in content.node_types}


def labels(content: Content) -> dict[uuid.UUID, tuple[str, ...]]:
    """The labels a read of each node type matches; from ``extends`` alone, so a flat view gives the same."""
    chains = {t.key: ancestors(content, t) for t in content.node_types}
    found = {}
    for t in content.node_types:
        below = [
            d.db_label for d in content.node_types if not d.abstract and any(a.key == t.key for a in chains[d.key])
        ]
        found[t.key] = tuple(([] if t.abstract else [t.db_label]) + sorted(below))
    return found


def flatten(content: Content) -> Content:
    """``content`` with each node type carrying its effective properties; edge types as they are."""
    types = effective(content)
    return Content(
        node_types=[t.model_copy(update={"properties": types[t.key].properties}) for t in content.node_types],
        edge_types=content.edge_types,
    )
