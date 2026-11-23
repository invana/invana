"""Reading the data back against the models: ``drift(graph)``.

Drift keeps the models and the database in step. It compares every model's
active version with the live database (its labels, relationship types and the
property keys seen on a sample of each label, and, on a connector with the
``indexes`` capability, its indexes and uniqueness constraints) and lists each
mismatch as a ``Finding``. It stores how many it found on the Graph and on each
model, which is what Studio's badges show::

    findings = await drift(session, graph, connector)   # also sets graph.drift and model.drift
    missing = [f for f in findings if f.kind == "index.missing"]   # what Repair creates

An index the database holds and no model declares is adopted into a model's
draft, which declares it from then on; nothing in the database changes::

    await adopt(session, model, IndexInfo(label="airport", keys=("icao",), kind=IndexKind.UNIQUE))
"""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.manifest import Capability
from invana.backend.connectors.sources.graph.base import GraphConnector, GraphSchema, IndexInfo, IndexKind
from invana.backend.core.db import utcnow
from invana.backend.core.errors import ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, IndexChoice, Model
from invana.backend.ontology.models.publish import wanted_indexes
from invana.backend.ontology.models.store import (
    NodeTypePatch,
    active_version,
    draft_version,
    list_models,
    start_draft,
    update_node_type,
    version_content,
)

FindingKind = Literal[
    "label.missing",
    "label.undeclared",
    "type.missing",
    "type.undeclared",
    "key.unseen",
    "key.undeclared",
    "index.missing",
    "index.undeclared",
]


class Finding(BaseModel):
    """One mismatch between a model's active version and the database."""

    kind: FindingKind
    model: str | None  # the model it belongs to; null for a label or type no model declares
    where: str  # type or type.property, else the database's own name
    message: str
    index: IndexInfo | None = None  # for index.missing and index.undeclared


def _what(index: IndexInfo) -> str:
    return "uniqueness constraint" if index.kind is IndexKind.UNIQUE else f"{index.kind.value} index"


def _where(content: Content, index: IndexInfo) -> str:
    """The type.property an index is on, as the model names them."""
    for t in content.node_types:
        if t.db_label == index.label:
            names = [p.name for p in t.properties if p.db_key in index.keys]
            return f"{t.name}.{', '.join(names or index.keys)}"
    return f"{index.label}({', '.join(index.keys)})"


async def actives(session: AsyncSession, graph: Graph) -> list[tuple[Model, Content]]:
    """Every model of ``graph`` that has an active version, with its content."""
    found = []
    for model in await list_models(session, graph):
        version = await active_version(session, model)
        if version is not None:
            found.append((model, await version_content(session, version)))
    return found


def _type_findings(models: list[tuple[Model, Content]], schema: GraphSchema) -> list[Finding]:
    """Labels, relationship types and property keys on one side only."""
    labels = {i.name: i for i in schema.node_labels if i.count}
    types = {i.name: i for i in schema.relationship_types if i.count}
    declared_labels = {t.db_label for _, content in models for t in content.node_types}
    declared_types = {e.db_type for _, content in models for e in content.edge_types}
    findings: list[Finding] = []
    for model, content in models:
        for t in content.node_types:
            info = labels.get(t.db_label)
            if info is None:
                message = f"{t.name}: no nodes are labelled {t.db_label}."
                findings.append(Finding(kind="label.missing", model=model.name, where=t.name, message=message))
                continue
            seen = set(info.properties)
            for p in t.properties:
                if p.db_key not in seen:
                    where = f"{t.name}.{p.name}"
                    message = f"{where}: {p.db_key} is on none of the sampled {t.db_label} nodes."
                    findings.append(Finding(kind="key.unseen", model=model.name, where=where, message=message))
            for key in sorted(seen - {p.db_key for p in t.properties}):
                where = f"{t.name}.{key}"
                message = f"{where}: {t.db_label} nodes hold {key}, which {t.name} does not declare."
                findings.append(Finding(kind="key.undeclared", model=model.name, where=where, message=message))
        for e in content.edge_types:
            if e.db_type not in types:
                message = f"{e.name}: no relationships are of type {e.db_type}."
                findings.append(Finding(kind="type.missing", model=model.name, where=e.name, message=message))
    for name in sorted(labels.keys() - declared_labels):
        message = f"{name}: {labels[name].count} nodes, in no model."
        findings.append(Finding(kind="label.undeclared", model=None, where=name, message=message))
    for name in sorted(types.keys() - declared_types):
        message = f"{name}: {types[name].count} relationships, in no model."
        findings.append(Finding(kind="type.undeclared", model=None, where=name, message=message))
    return findings


def _index_findings(models: list[tuple[Model, Content]], present: list[IndexInfo]) -> list[Finding]:
    """Indexes and constraints declared but missing, or present on a declared label but undeclared."""
    present_targets = {i.target for i in present}
    owners = {t.db_label: (m, content) for m, content in models for t in content.node_types}
    wanted_targets = set()
    findings: list[Finding] = []
    for model, content in models:
        for index in sorted(wanted_indexes(content), key=lambda i: i.default_name()):
            wanted_targets.add(index.target)
            if index.target not in present_targets:
                where = _where(content, index)
                message = f"{where}: the {_what(index)} is missing from the database."
                findings.append(
                    Finding(kind="index.missing", model=model.name, where=where, message=message, index=index)
                )
    for index in present:
        owner = owners.get(index.label)
        if owner is not None and index.target not in wanted_targets:
            where = _where(owner[1], index)
            message = f"{where}: a {_what(index)} in the database that no model declares."
            findings.append(
                Finding(kind="index.undeclared", model=owner[0].name, where=where, message=message, index=index)
            )
    return findings


async def drift(session: AsyncSession, graph: Graph, connector: GraphConnector) -> list[Finding]:
    """Every mismatch between the active versions and the database; stores the counts on the Graph and its models."""
    models = await actives(session, graph)
    findings = _type_findings(models, await connector.schema())
    if Capability.INDEXES in connector.manifest.capabilities:
        findings += _index_findings(models, await connector.indexes())
    graph.drift = len(findings)
    graph.drift_checked_at = utcnow()
    for model in await list_models(session, graph):
        model.drift = sum(1 for f in findings if f.model == model.name)
    await session.flush()
    return findings


async def adopt(session: AsyncSession, model: Model, index: IndexInfo) -> None:
    """Declare ``index`` on its property in the model's draft (started if there is none), as unique or an index."""
    if len(index.keys) != 1:
        raise ValidationFailed("Only an index on one key can be adopted; a model declares indexes per property.")
    draft = await draft_version(session, model) or await start_draft(session, model)
    content = await version_content(session, draft)
    node = next((t for t in content.node_types if t.db_label == index.label), None)
    if node is None:
        raise ValidationFailed(f"{model.name} has no node type labelled {index.label}.")
    if not any(p.db_key == index.keys[0] for p in node.properties):
        raise ValidationFailed(f"{node.name} does not declare {index.keys[0]}; add the property first.")
    properties = [
        p.model_copy(update={"unique": True} if index.kind is IndexKind.UNIQUE else {"index": IndexChoice(index.kind)})
        if p.db_key == index.keys[0]
        else p
        for p in node.properties
    ]
    await update_node_type(session, model, node.key, NodeTypePatch(properties=properties))
