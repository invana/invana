"""A page set's fit as the shape a page is extracted into, and an extract split into node and edge rows.

``plan`` reads a model's active version: the root type (what each page is about) and the edge types followed from it,
at most two hops. ``schema`` is the nested JSON Schema the service extracts a page into: the root's properties, and
for each followed edge type a list named after it whose items are the far type's properties plus ``_edge`` (the edge
type's own). ``Rows`` takes each page's extract and splits it: every nested item a row of its type, every nesting a
row of its edge type ``{_from, _to, …}``, keys normalised, one row a key::

    p = plan(content, "Landscape", PageSetFit(root="company", follow=[PageSetFollow(edge="offers", source="company")]))
    rows = Rows(p)
    rows.add(extract, url="https://acme.io/", at="2026-12-07T10:00:00Z")
    rows.nodes["company"]      # {"acme.io": {"domain": "acme.io", "name": "Acme", "_source_url": …}}
    rows.edges["offers"]       # {("acme.io", "acme-graph"): {"_from": "acme.io", "_to": "acme-graph", …}}

Edges are made from the nesting, never written by the LLM, so every ``_from`` and ``_to`` is a key of a node row.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

from invana.backend.core.errors import ValidationFailed
from invana.backend.ontology.models.base import Content, EdgeTypeShape, NodeTypeShape, Property, Range
from pydantic import BaseModel, Field

MAX_HOPS = 2
JSON_TYPE = {
    Range.STRING: "string",
    Range.INT: "integer",
    Range.FLOAT: "number",
    Range.BOOL: "boolean",
    Range.DATE: "string",
    Range.DATETIME: "string",
    Range.MONEY: "number",
    Range.ENUM: "string",
}


class PageSetFollow(BaseModel):
    """An edge type read from a type already in the shape: out (that type is its source) or in (its target)."""

    edge: str = Field(description="The edge type's name.")
    source: str = Field(description="The node type it is followed from: the root, or one already followed.")
    direction: Literal["out", "in"] = "out"


class PageSetFit(BaseModel):
    """The model a page set fits: what each page is about, how many to a page, and the edge types to follow."""

    graph: str | None = None  # the Graph's name; a proposal's is the session's
    model: str
    root: str
    many: bool = False  # several root records a page: a list or a search result page
    follow: list[PageSetFollow] = []


@dataclass
class Node:
    """A node type in the shape, and the edge types followed from it."""

    name: str
    key: str
    properties: list[Property]
    follows: list[Edge] = field(default_factory=list)


@dataclass
class Edge:
    """A followed edge type, its own properties, and the node type at its far end."""

    name: str
    direction: Literal["out", "in"]
    properties: list[Property]
    node: Node


@dataclass
class Plan:
    """A fit read against one version of its model."""

    model: str
    root: Node
    many: bool
    nodes: list[str]  # every node type in the shape, once
    edges: list[str]  # every edge type in the shape, once


def _key(t: NodeTypeShape) -> str:
    found = next((p.name for p in t.properties if p.key), None)
    if found is None:
        raise ValidationFailed(f"{t.name} has no key, so its records can't be named; give it one before fetching it.")
    return found


def plan(content: Content, model: str, fit: PageSetFit) -> Plan:
    """The fit read against ``content``; ``ValidationFailed`` names the type or edge type that does not fit."""
    nodes = {t.name: t for t in content.node_types}
    by_key = {t.key: t for t in content.node_types}
    if fit.root not in nodes:
        raise ValidationFailed(f"{model} has no node type {fit.root}.")
    if nodes[fit.root].abstract:
        raise ValidationFailed(f"{fit.root} is abstract and holds no records of its own.")
    placed: dict[str, tuple[Node, int]] = {}
    root = Node(fit.root, _key(nodes[fit.root]), list(nodes[fit.root].properties))
    placed[fit.root] = (root, 0)
    edge_names: list[str] = []
    for f in fit.follow:
        edge = next((e for e in content.edge_types if e.name == f.edge), None)
        if not isinstance(edge, EdgeTypeShape):
            raise ValidationFailed(f"{model} has no edge type {f.edge}.")
        if f.source not in placed:
            raise ValidationFailed(
                f"{f.edge} is followed from {f.source}, which is not the root or a type followed before it."
            )
        near, far = (edge.source_key, edge.target_key) if f.direction == "out" else (edge.target_key, edge.source_key)
        if by_key[near].name != f.source:
            raise ValidationFailed(f"{f.edge} does not go {f.direction} from {f.source}.")
        parent, hops = placed[f.source]
        if hops + 1 > MAX_HOPS:
            raise ValidationFailed(f"{f.edge} is a hop too far: a page set follows at most {MAX_HOPS} hops.")
        target = by_key[far]
        child = Node(target.name, _key(target), list(target.properties))
        parent.follows.append(Edge(edge.name, f.direction, list(edge.properties), child))
        placed.setdefault(target.name, (child, hops + 1))
        edge_names.append(edge.name)
    return Plan(model, root, fit.many, list(dict.fromkeys(n for n in placed)), list(dict.fromkeys(edge_names)))


def _property(p: Property) -> dict[str, Any]:
    if p.range is Range.POINT:
        found: dict[str, Any] = {"type": "object", "properties": {"lat": {"type": "number"}, "lon": {"type": "number"}}}
    else:
        found = {"type": JSON_TYPE[p.range]}
        if p.range is Range.ENUM and p.values:
            found["enum"] = p.values
    if p.multivalued:
        found = {"type": "array", "items": found}
    if p.description:
        found["description"] = p.description
    return found


def _object(properties: list[Property]) -> dict[str, Any]:
    return {"type": "object", "properties": {p.name: _property(p) for p in properties}}


def _node(n: Node) -> dict[str, Any]:
    out = _object(n.properties)
    out["required"] = [n.key]
    for e in n.follows:
        item = _node(e.node)
        if e.properties:
            item["properties"]["_edge"] = _object(e.properties)
        out["properties"][e.name] = {"type": "array", "items": item}
    return out


def schema(p: Plan) -> dict[str, Any]:
    """The JSON Schema a page is extracted into."""
    root = _node(p.root)
    if p.many:
        return {"type": "object", "properties": {"items": {"type": "array", "items": root}}}
    return root


URL = re.compile(r"^(https?://)?(www\.)?", re.I)


def normal_key(value: Any) -> str | None:
    """A key as it links: trimmed, its whitespace collapsed and lower-cased; a URL also loses its scheme, ``www.`` and
    trailing ``/``. None for an empty value."""
    if value is None:
        return None
    text = " ".join(str(value).split()).lower()
    if "://" in text or text.startswith("www."):
        text = URL.sub("", text).rstrip("/")
    return text or None


@dataclass
class Rows:
    """A fetch's rows as they are split: one per key and type, edges by their two keys, and what was dropped."""

    plan: Plan
    nodes: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    edges: dict[str, dict[tuple[str, str], dict[str, Any]]] = field(default_factory=dict)
    no_key: Counter[str] = field(default_factory=Counter)
    conflicts: Counter[str] = field(default_factory=Counter)

    def add(self, extract: Any, *, url: str, at: str, query: str | None = None) -> None:
        """Split one page's extract into rows."""
        stamp = {"_source_url": url, "_fetched_at": at} | ({"_query": query} if query else {})
        found = extract.get("items", []) if self.plan.many and isinstance(extract, dict) else [extract]
        for item in found if isinstance(found, list) else []:
            self._node(self.plan.root, item, stamp)

    def _node(self, n: Node, item: Any, stamp: dict[str, Any]) -> str | None:
        if not isinstance(item, dict):
            return None
        key = normal_key(item.get(n.key))
        if key is None:
            self.no_key[n.name] += 1
            return None
        row = {p.name: item[p.name] for p in n.properties if item.get(p.name) is not None} | {n.key: key}
        held = self.nodes.setdefault(n.name, {})
        if key in held:
            kept = held[key]
            for name, value in row.items():
                if kept.get(name) is None:
                    kept[name] = value
                elif kept[name] != value:
                    self.conflicts[n.name] += 1
        else:
            held[key] = row | stamp
        for e in n.follows:
            for child in item.get(e.name) or []:
                far = self._node(e.node, child, stamp)
                if far is None:
                    continue
                ends = (key, far) if e.direction == "out" else (far, key)
                edge = child.get("_edge") if isinstance(child.get("_edge"), dict) else {}
                values = {p.name: edge[p.name] for p in e.properties if edge.get(p.name) is not None}
                self.edges.setdefault(e.name, {}).setdefault(ends, {"_from": ends[0], "_to": ends[1]} | values | stamp)
        return key
