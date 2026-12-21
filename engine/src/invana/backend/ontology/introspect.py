"""Reading the data back against the models: ``draft_from_data()`` and ``drift(graph)``.

A model can be drafted from the data: the picked labels become node types,
their keys properties whose range is inferred from a profile of their values,
and the relationship types joining them edge types. Each choice comes back with
a one-line reason; the model is an ordinary draft from then on::

    model, reasons = await draft_from_data(
        session, graph, connector, name="AirRoutes", labels=["airport"], actor=caller
    )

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

    await adopt(session, model, IndexInfo(label="airport", keys=("icao",), kind=IndexKind.UNIQUE), caller)
"""

import re
from typing import Literal

from pydantic import BaseModel, computed_field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.record.recorder import set_checked
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import (
    PROFILE_SAMPLE,
    GraphSchema,
    IndexInfo,
    IndexKind,
    ValueProfile,
    ValueType,
)
from invana.backend.connectors.sources.graph.tools import LIST_INDEXES, PROFILE_DATA, READ_SCHEMA
from invana.backend.connectors.tools import Feature, feature
from invana.backend.core.db import utcnow
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.actors import Caller
from invana.backend.ontology.models.base import (
    Content,
    IndexChoice,
    Model,
    ModelVersion,
    Property,
    Range,
    is_provenance,
)
from invana.backend.ontology.models.changes import ChangeOp
from invana.backend.ontology.models.publish import TAKES, wanted_indexes
from invana.backend.ontology.models.schema import NO_SCHEMA, SchemaService
from invana.backend.ontology.models.store import (
    EdgeTypeIn,
    ModelDraft,
    NodeTypeIn,
    NodeTypePatch,
    actives,
    check_model_name,
    create_model_from_draft,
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
    "range.unfit",
    "index.missing",
    "index.undeclared",
]


KEY_ORDER = ("id", "code")
ENUM_MOST = 12  # distinct strings, at most, for a possible enum
ENUM_REPEAT = 5  # times each is seen, on average

DRAFT_FROM_DATA = Feature("draft_from_data", "Draft a model from the data", (READ_SCHEMA, PROFILE_DATA))
DRIFT = Feature("drift", "Check drift", (READ_SCHEMA, LIST_INDEXES, PROFILE_DATA))


class Choice(BaseModel):
    """One choice drafting made from the data, and why."""

    source: str  # what was read: "label Aircraft", "Aircraft.tail", "OPERATED_BY"
    became: str  # what it became: "Aircraft", "tail · key", "seats · int"
    why: str
    look: bool = False  # a person should decide: a possible enum, no key found


class DraftedType(BaseModel):
    """A node type as drafted."""

    name: str
    properties: int
    key: str | None  # None when no property was distinct in every sampled node


class DraftedEdge(BaseModel):
    """An edge type as drafted."""

    name: str
    source: str
    target: str


class Drafted(BaseModel):
    """What drafting a model from the data read and chose, kept on its v1."""

    labels: int
    relationship_types: int
    nodes_read: int  # the nodes of the picked labels, counted
    sample_per_label: int  # the most nodes one label's profile reads
    node_types: list[DraftedType]
    edge_types: list[DraftedEdge]
    choices: list[Choice]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def choices_count(self) -> int:
        """How many choices drafting made."""
        return len(self.choices)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def look_count(self) -> int:
        """How many of them a person should look at."""
        return sum(c.look for c in self.choices)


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
            for key in sorted(k for k in seen - {p.db_key for p in t.properties} if not is_provenance(k)):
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


async def _range_findings(models: list[tuple[Model, Content]], connector: Guarded, held: set[str]) -> list[Finding]:
    """Properties whose sampled values have a type their range does not take."""
    findings: list[Finding] = []
    for model, content in models:
        for t in content.node_types:
            if t.db_label not in held or not t.properties:
                continue
            profiles = await connector.profile(t.db_label, tuple(p.db_key for p in t.properties))
            for p, profile in zip(t.properties, profiles, strict=True):
                unfit = {k: n for k, n in profile.types.items() if k not in TAKES[p.range]}
                if unfit:
                    where = f"{t.name}.{p.name}"
                    message = (
                        f"{where}: {p.range.value}, but {sum(unfit.values())} of {sum(profile.types.values())} "
                        f"sampled values are {', '.join(sorted(unfit))}."
                    )
                    findings.append(Finding(kind="range.unfit", model=model.name, where=where, message=message))
    return findings


@feature(DRIFT)
async def drift(
    session: AsyncSession, graph: Graph, connector: Guarded, schema: SchemaService = NO_SCHEMA
) -> list[Finding]:
    """Every mismatch between the active versions and the database; stores the counts on the Graph, its models and
    today's activity, and the labels no model declares on the Graph."""
    models = [  # an abstract type has no label of its own; its subtypes are checked under theirs
        (m, c.model_copy(update={"node_types": [t for t in c.node_types if not t.abstract]}))
        for m, c in await actives(session, graph)
    ]
    held = await connector.schema()
    findings = _type_findings(models, held)
    findings += await _range_findings(models, connector, {i.name for i in held.node_labels if i.count})
    if schema.manages(connector):
        findings += _index_findings(models, await connector.indexes())
    graph.drift = len(findings)
    graph.drift_checked_at = utcnow()
    counts = {i.name: i.count for i in held.node_labels}
    graph.undeclared = [
        {"label": f.where, "count": counts.get(f.where, 0)} for f in findings if f.kind == "label.undeclared"
    ]
    by_model = {}
    for model in await list_models(session, graph):
        model.drift = by_model[model.id] = sum(1 for f in findings if f.model == model.name)
    await session.flush()
    await set_checked(session, graph.id, "drift", graph.drift, by_model)
    return findings


async def adopt(session: AsyncSession, model: Model, index: IndexInfo, actor: Caller) -> None:
    """Declare ``index`` on its property in the model's draft (started if there is none), as unique or an index;
    recorded as an ``adopt`` edit."""
    if len(index.keys) != 1:
        raise ValidationFailed("Only an index on one key can be adopted; a model declares indexes per property.")
    draft = await draft_version(session, model) or await start_draft(session, model, created_by=actor.id)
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
    await update_node_type(
        session, model, node.key, NodeTypePatch(properties=properties), actor=actor, op=ChangeOp.ADOPT
    )


# ── drafting from the data ──────────────────────────────────────────────────


def _name(raw: str) -> str:
    """A database name as a model name: letters, digits and ``_``, not starting with a digit."""
    name = re.sub(r"[^A-Za-z0-9_]", "_", raw)[:63]
    return name if re.match(r"[A-Za-z_]", name) else f"_{name}"[:63]


RANGE_RULES: tuple[tuple[set[ValueType], bool, Range, str], ...] = (
    # (types, whether the sample's types must be exactly these or may be a subset, range, why)
    ({"int"}, True, Range.INT, "all {n} sampled values are whole numbers"),
    ({"int", "float"}, False, Range.FLOAT, "the {n} sampled values are whole and fractional numbers"),
    ({"bool"}, True, Range.BOOL, "every sampled value is true or false"),
    ({"date"}, True, Range.DATE, "every sampled value is a date"),
    ({"date", "datetime"}, False, Range.DATETIME, "the sampled values are dates and times"),
)


def infer_range(profile: ValueProfile) -> tuple[Range, str]:
    """The range a profile's values fit, and why."""
    types, values = set(profile.types), sum(profile.types.values())
    for rule, exact, value_range, why in RANGE_RULES:
        if types and (types == rule if exact else types <= rule):
            return value_range, why.format(n=values)
    if not types:
        return Range.STRING, "no values were sampled, so string"
    if types != {"string"}:
        return Range.STRING, f"a mix of {', '.join(sorted(types))}, so string"
    if profile.distinct <= ENUM_MOST and values >= ENUM_REPEAT * profile.distinct:
        return Range.STRING, f"text with {profile.distinct} distinct values, a possible enum"
    return Range.STRING, "the sampled values are text"


def _key_order(name: str) -> tuple[int, str]:
    if name in KEY_ORDER:
        return KEY_ORDER.index(name), name
    return (len(KEY_ORDER), name) if name.endswith("_id") else (len(KEY_ORDER) + 1, name)


def _draft_node_type(
    label: str, count: int, profiles: list[ValueProfile]
) -> tuple[NodeTypeIn, DraftedType, list[Choice]]:
    """One label's node type from its profiled keys: a range per key, the key if one is distinct, each choice why."""
    type_name = _name(label)
    choices = [Choice(source=f"label {label}", became=type_name, why=f"one node type for the {count:,} {label} nodes")]
    properties: list[Property] = []
    whys: list[str] = []
    for profile in profiles:
        prop = _name(profile.key)
        value_range, why = infer_range(profile)
        properties.append(Property(name=prop, property=None if prop == profile.key else profile.key, range=value_range))
        whys.append(why)
    distinct = [
        p
        for p, profile in zip(properties, profiles, strict=True)
        if profile.sampled and not profile.empty and profile.distinct == profile.sampled
    ]
    key = min(distinct, key=lambda p: _key_order(p.name)) if distinct else None
    for p, profile, why in zip(properties, profiles, whys, strict=True):
        source = f"{label}.{profile.key}"
        if p is key:
            keyed = f"distinct in all {profile.sampled:,} sampled nodes, never empty"
            choices.append(Choice(source=source, became=f"{p.name} · key", why=keyed))
        else:
            enum = why.endswith("a possible enum")
            choices.append(Choice(source=source, became=f"{p.name} · {p.range.value}", why=why, look=enum))
    if key is None:
        choices.append(
            Choice(
                source=f"label {label}",
                became="no key",
                why="no property is distinct in every sampled node; pick one by hand",
                look=True,
            )
        )
    else:
        properties = [p.model_copy(update={"key": True, "required": True}) if p is key else p for p in properties]
    node_type = NodeTypeIn(name=type_name, label=None if type_name == label else label, properties=properties)
    return node_type, DraftedType(name=type_name, properties=len(properties), key=key.name if key else None), choices


@feature(DRAFT_FROM_DATA)
async def draft_from_data(
    session: AsyncSession, graph: Graph, connector: Guarded, *, name: str, labels: list[str], actor: Caller
) -> tuple[Model, Drafted]:
    """A model whose v1 draft holds ``labels`` and the relationship types joining them; what was read and each choice
    with its reason are kept on the v1 as its drafted record."""
    check_model_name(name)
    if not labels:
        raise ValidationFailed("Pick at least one label to draft a model from.")
    schema = await connector.schema()
    held = {i.name: i for i in schema.node_labels if i.count}
    unknown = [label for label in labels if label not in held]
    if unknown:
        raise ValidationFailed(f"{graph.name} holds no nodes labelled {', '.join(unknown)}.")
    choices: list[Choice] = []
    node_types: list[NodeTypeIn] = []
    drafted_types: list[DraftedType] = []
    for label in labels:
        keys = tuple(k for k in held[label].properties if not is_provenance(k))
        node_type, drafted_type, made = _draft_node_type(label, held[label].count, await connector.profile(label, keys))
        node_types.append(node_type)
        drafted_types.append(drafted_type)
        choices += made
    joins = [
        j
        for j in await connector.joins([t.name for t in schema.relationship_types if t.count])
        if j.source in labels and j.target in labels
    ]
    edge_types: list[EdgeTypeIn] = []
    drafted_edges: list[DraftedEdge] = []
    for join in joins:
        pairs = sum(1 for j in joins if j.type == join.type)
        edge = _name(join.type if pairs == 1 else f"{join.type}_{join.source}_{join.target}")
        source, target = _name(join.source), _name(join.target)
        edge_types.append(
            EdgeTypeIn(name=edge, type=None if edge == join.type else join.type, source=source, target=target)
        )
        drafted_edges.append(DraftedEdge(name=edge, source=source, target=target))
        choices.append(Choice(source=join.type, became=edge, why=f"joins {join.source} to {join.target}"))
    drafted = Drafted(
        labels=len(labels),
        relationship_types=len({j.type for j in joins}),
        nodes_read=sum(held[label].count for label in labels),
        sample_per_label=PROFILE_SAMPLE,
        node_types=drafted_types,
        edge_types=drafted_edges,
        choices=choices,
    )
    model = await create_model_from_draft(
        session, graph, ModelDraft(name=name, node_types=node_types, edge_types=edge_types), actor=actor
    )
    version = await draft_version(session, model)
    if version is not None:
        version.drafted = drafted.model_dump(mode="json", exclude={"choices_count", "look_count"})
        await session.flush()
    return model, drafted


async def drafted_record(session: AsyncSession, model: Model) -> Drafted:
    """The drafted record of ``model``'s v1, kept after it is published; ``NotFound`` when it was not drafted from
    the data."""
    record = await session.scalar(
        select(ModelVersion.drafted).where(ModelVersion.model_id == model.id, ModelVersion.drafted.is_not(None))
    )
    if record is None:
        raise NotFound(f"{model.name} was not drafted from the data.")
    return Drafted.model_validate(record)
