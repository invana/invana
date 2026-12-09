"""Targets: how a policy row names properties, matched against a Graph's active versions.

A target names a property (``Model.Type.property``), a property on every type (``*.property``), every property of a
type (``Model.Type``; a type named covers its subtypes), or every property a tag reaches (``tag:pii``: tagged itself,
or its type or an ancestor of its type tagged). A tag reaches properties only, never a whole type::

    found = resolve_target("tag:pii", await actives(session, graph))  # [(Model.Type, property, reason), …]
    in_use = await tags_in_use(session, graph)                        # each tag and the properties it reaches
"""

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape, Property, Status
from invana.backend.ontology.models.hierarchy import lineage, tags_of
from invana.backend.ontology.models.store import actives

TAG_TARGET = "tag:"


class TagUse(BaseModel):
    """A tag carried in the active versions, and how many properties it reaches."""

    tag: str
    properties: int


def _type_tags(content: Content, t: NodeTypeShape | EdgeTypeShape) -> set[str]:
    return tags_of(content, t) if isinstance(t, NodeTypeShape) else set(t.tags)


def reach(models: list[tuple[Model, Content]]) -> list[tuple[str, Property, set[str], bool]]:
    """Every property of the active versions: its ``Model.Type``, the tags that reach it, and whether it or its type
    is deprecated."""
    found = []
    for model, content in models:
        for t in [*content.node_types, *content.edge_types]:
            on_type = _type_tags(content, t)
            for p in t.properties:
                deprecated = Status.DEPRECATED in (t.status, p.status)
                found.append((f"{model.name}.{t.name}", p, on_type | set(p.tags), deprecated))
    return found


def resolve_target(target: str, models: list[tuple[Model, Content]]) -> list[tuple[str, str, str]]:
    """The (``Model.Type``, property, reason) ``target`` names; a type named covers its subtypes."""
    if target.startswith(TAG_TARGET):
        tag = target.removeprefix(TAG_TARGET)
        return [
            (name, p.name, " · ".join([f"tagged {tag}"] + (["deprecated"] if deprecated else [])))
            for name, p, tags, deprecated in reach(models)
            if tag in tags
        ]
    parts = target.split(".")
    found = []
    for model, content in models:
        chains = lineage(content)
        for t in [*content.node_types, *content.edge_types]:
            name = f"{model.name}.{t.name}"
            names = chains.get(t.key, (t.name,))
            for p in t.properties:
                if (
                    (len(parts) == 3 and parts[0] == model.name and parts[1] in names and parts[2] == p.name)
                    or (len(parts) == 2 and parts[0] == "*" and parts[1] == p.name)
                    or (len(parts) == 2 and parts[0] == model.name and parts[1] in names)
                ):
                    found.append((name, p.name, "deprecated" if Status.DEPRECATED in (t.status, p.status) else ""))
    return found


async def tags_in_use(session: AsyncSession, graph: Graph) -> list[TagUse]:
    """Each tag carried in ``graph``'s active versions, by name, with the number of properties it reaches."""
    counts: dict[str, int] = {}
    for _, _, tags, _ in reach(await actives(session, graph)):
        for tag in tags:
            counts[tag] = counts.get(tag, 0) + 1
    return [TagUse(tag=t, properties=n) for t, n in sorted(counts.items())]
