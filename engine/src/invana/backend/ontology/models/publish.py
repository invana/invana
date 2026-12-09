"""Publishing a draft: its database changes first, then its state.

A node type property asks for an index (``index``) or a uniqueness constraint
(``unique``, and every ``key``). Each concrete node type asks for those of its
effective properties on its own label, inherited ones included; an abstract type
has no label and asks for none. An inherited ``key`` or ``unique`` is therefore
unique within each label, not across siblings, and the draft check warns of it.
Invana never writes a
customer's schema, so publishing creates nothing and the indexes stay declared; the
enterprise edition's ``schema`` service ([schema.py](schema.py)) creates what the draft
asks for and the database lacks, unless the connection is read only. The version goes
active only when every change succeeds; when one fails it stays a draft and the error
says what was applied.

A stitch whose end the published version no longer has is marked removed;
the draft check says so first. Before any change, the data is counted against the draft: a uniqueness
constraint publish would create over values that already repeat refuses the
publish; a ``required``, ``min``, ``max`` or allowed-values rule that is new or
changed on a node type, which the database never enforces, only warns::

    check = await check_draft(session, model, connector)     # staged diff, issues, index changes
    version = await publish(session, model, connector, note="…", publisher_id=user.id, schema=services.schema)

Repair is the same database step for the active version when the database has
lost what it declares (an index dropped by hand): it creates what is missing,
behind the same pre-check, and makes no new version since the model did not
change::

    created = await repair(session, model, connector)   # the indexes and constraints it created

Drop removes one index or constraint the database holds, by its own name, on one of the active version's labels;
never from a publish, and only through the same ``schema`` service::

    dropped = await drop(session, model, connector, "invana_airport_city", schema)   # the index it dropped
"""

import uuid
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import IndexChange, IndexInfo, IndexKind, ValueRule
from invana.backend.connectors.sources.graph.tools import LIST_INDEXES, PROFILE_DATA
from invana.backend.connectors.tools import Feature, feature
from invana.backend.core.db import utcnow
from invana.backend.core.errors import Conflict, NotFound, ValidationFailed
from invana.backend.ontology.errors import (
    PublishChangeFailed,
    PublishPrecheckFailed,
    VersionInvalid,
    VersionNothingStaged,
)
from invana.backend.ontology.models.base import (
    Content,
    IndexChoice,
    Model,
    ModelVersion,
    NodeTypeShape,
    Property,
    Range,
    VersionState,
)
from invana.backend.ontology.models.diff import Change, diff
from invana.backend.ontology.models.hierarchy import effective, flatten
from invana.backend.ontology.models.schema import NO_SCHEMA, SchemaService, is_read_only
from invana.backend.ontology.models.store import active_version, require_draft, version_content
from invana.backend.ontology.models.validate import Issue, validate_content
from invana.backend.ontology.stitches import remove_dropped_stitches, stitches_dropped_by

CHECK_DRAFT = Feature("check_draft", "Check a draft against the data", (LIST_INDEXES, PROFILE_DATA))
PUBLISH = Feature("publish", "Publish a model", (LIST_INDEXES, PROFILE_DATA))
REPAIR = Feature("repair", "Repair a model's indexes", (LIST_INDEXES, PROFILE_DATA))
DROP = Feature("drop_index", "Drop one of a model's indexes", (LIST_INDEXES,))


class IndexPlan(BaseModel):
    """What publishing the draft would change in the database."""

    supported: bool  # false: Invana changes nothing in the database
    create: list[IndexInfo] = []


Rule = Literal["unique", "shared", "required", "min", "max", "values", "stitch", "world"]


class Precheck(BaseModel):
    """What the data holds against one of the draft's rules; only a repeat under a new unique constraint refuses."""

    where: str  # type.property
    rule: Rule
    count: int  # repeating values for unique, else the nodes breaking the rule
    refuses: bool
    message: str


class DraftCheck(BaseModel):
    """Everything a person sees before publishing a draft."""

    number: int
    staged: list[Change]
    issues: list[Issue]
    indexes: IndexPlan
    prechecks: list[Precheck]


def wanted_indexes(content: Content) -> set[IndexInfo]:
    """The indexes and uniqueness constraints ``content``'s concrete node types ask for, inherited ones included."""
    wanted: set[IndexInfo] = set()
    for t in flatten(content).node_types:
        if t.abstract:
            continue
        for p in t.properties:
            unique = p.key or p.unique
            if unique:
                wanted.add(IndexInfo(label=t.db_label, keys=(p.db_key,), kind=IndexKind.UNIQUE))
            # A uniqueness constraint is backed by a range index of its own; a second one is refused.
            if p.index is not IndexChoice.NONE and not (unique and p.index is IndexChoice.RANGE):
                wanted.add(IndexInfo(label=t.db_label, keys=(p.db_key,), kind=IndexKind(p.index.value)))
    return wanted


async def plan_indexes(
    draft: Content, active: Content | None, connector: Guarded | None, schema: SchemaService = NO_SCHEMA
) -> IndexPlan:
    """What the draft asks for that the database lacks. Unsupported unless ``schema`` manages this database and its
    connection is not read only: Invana itself never does."""
    if connector is None or not schema.manages(connector) or is_read_only(connector):
        return IndexPlan(supported=False)
    present = {i.target for i in await connector.indexes()}
    return IndexPlan(
        supported=True,
        create=sorted((i for i in wanted_indexes(draft) if i.target not in present), key=lambda i: i.default_name()),
    )


def allowed_values(p: Property) -> list[str] | None:
    """The values a property may hold, if it is limited to some."""
    if p.constraint and p.constraint.values:
        return p.constraint.values
    return p.values if p.range is Range.ENUM and p.values else None


def soft_rules(p: Property, before: Property | None) -> list[tuple[Rule, ValueRule]]:
    """The rules on ``p`` that are new or changed since ``before``, as the connector counts them."""

    def changed(read: Callable[[Property], object]) -> bool:
        return before is None or read(p) != read(before)

    rules: list[tuple[Rule, ValueRule]] = []
    if p.required and changed(lambda x: x.required):
        rules.append(("required", ValueRule(kind="missing")))
    low = p.constraint.min if p.constraint else None
    if low is not None and changed(lambda x: x.constraint and x.constraint.min):
        rules.append(("min", ValueRule(kind="below", bound=low)))
    high = p.constraint.max if p.constraint else None
    if high is not None and changed(lambda x: x.constraint and x.constraint.max):
        rules.append(("max", ValueRule(kind="above", bound=high)))
    allowed = allowed_values(p)
    if allowed and changed(allowed_values):
        rules.append(("values", ValueRule(kind="outside", values=allowed)))
    return rules


def _repeats(values: int, nodes: int) -> str:
    return f"{values} value{' is' if values == 1 else 's are'} held by more than one node ({_nodes(nodes)} in all)"


def _nodes(count: int) -> str:
    return f"{count} node{'' if count == 1 else 's'}"


def _warning(where: str, rule: Rule, count: int, p: Property) -> str:
    match rule:
        case "required":
            return f"{where}: {_nodes(count)} without a value."
        case "min":
            return f"{where}: {_nodes(count)} below {p.constraint.min if p.constraint else ''}."
        case "max":
            return f"{where}: {_nodes(count)} above {p.constraint.max if p.constraint else ''}."
    return f"{where}: {_nodes(count)} with a value outside {', '.join(allowed_values(p) or [])}."


async def precheck(
    draft: Content, active: Content | None, plan: IndexPlan, connector: Guarded | None
) -> list[Precheck]:
    """Count the data against the draft: repeats under the unique constraints ``plan`` creates, and new rules."""
    if connector is None:
        return []
    creating = {i.target for i in plan.create if i.kind is IndexKind.UNIQUE}
    found: list[Precheck] = []
    draft, active = flatten(draft), flatten(active) if active else None
    for t in draft.node_types:
        if t.abstract:
            continue
        before: NodeTypeShape | None = next((a for a in active.node_types if a.key == t.key), None) if active else None
        for p in t.properties:
            where = f"{t.name}.{p.name}"
            if (t.db_label, (p.db_key,), IndexKind.UNIQUE) in creating:
                repeats = await connector.duplicates(t.db_label, (p.db_key,))
                if repeats.values:
                    message = f"{where}: {_repeats(repeats.values, repeats.nodes)}."
                    found.append(
                        Precheck(where=where, rule="unique", count=repeats.values, refuses=True, message=message)
                    )
            was = next((q for q in before.properties if q.name == p.name), None) if before else None
            for rule, value_rule in soft_rules(p, was):
                count = await connector.violations(t.db_label, p.db_key, value_rule)
                if count:
                    message = _warning(where, rule, count, p)
                    found.append(Precheck(where=where, rule=rule, count=count, refuses=False, message=message))
    return found


async def _world_reads_dropped(session: AsyncSession, model: Model, content: Content) -> list[Precheck]:
    """Properties a World's fields, conditions or neighbourhood seed read that ``content`` drops; after publish those
    Worlds refuse reads until they are changed."""
    from invana.backend.ontology.scope.conditions import (  # noqa: PLC0415 — scope builds on models
        CONDITION,
        WorldCondition,
        read_properties,
    )
    from invana.backend.ontology.scope.fields import WorldField  # noqa: PLC0415
    from invana.backend.ontology.scope.world import World  # noqa: PLC0415

    reads: list[tuple[str, uuid.UUID, set[str], str]] = []  # World, type key, properties, what reads them
    for field, world in await session.execute(
        select(WorldField, World.name)
        .join(World, World.id == WorldField.world_id)
        .where(WorldField.model_id == model.id)
    ):
        reads.append((world, field.type_key, {field.property}, f"its {field.field.value} field"))
    for row, world in await session.execute(
        select(WorldCondition, World.name)
        .join(World, World.id == WorldCondition.world_id)
        .where(WorldCondition.model_id == model.id)
    ):
        reads.append((world, row.type_key, read_properties(CONDITION.validate_python(row.condition)), "its condition"))
    seeded = select(World).where(World.graph_id == model.graph_id, World.neighbourhood.is_not(None))
    for world in await session.scalars(seeded):
        seed = world.neighbourhood["seed"]  # type: ignore[index]
        if seed["model"] == str(model.id) and seed["where"]:
            where = read_properties(CONDITION.validate_python(seed["where"]))
            reads.append((world.name, uuid.UUID(seed["type"]), where, "its neighbourhood's seed"))
    found = []
    for world, type_key, properties, reader in reads:
        shape = next((t for t in [*content.node_types, *content.edge_types] if t.key == type_key), None)
        if shape is None:
            continue
        for name in sorted(properties - {p.name for p in shape.properties}):
            where = f"{model.name}.{shape.name}.{name}"
            found.append(
                Precheck(
                    where=where,
                    rule="world",
                    count=1,
                    refuses=False,
                    message=f"World {world} filters on {where}, which this draft removes; it will refuse reads until "
                    f"{reader} is changed.",
                )
            )
    return found


def shared_uniques(content: Content) -> list[Precheck]:
    """A key or unique property a type passes to more than one label: unique within each, not across them."""
    found = []
    for t in effective(content).values():
        if len(t.labels) < 2:
            continue
        for p in t.shape.properties:
            if p.key or p.unique:
                where = f"{t.shape.name}.{p.name}"
                found.append(
                    Precheck(
                        where=where,
                        rule="shared",
                        count=len(t.labels),
                        refuses=False,
                        message=f"{where} is unique within each of {', '.join(t.labels)}, not across them: no "
                        "supported database enforces uniqueness across labels.",
                    )
                )
    return found


@feature(CHECK_DRAFT)
async def check_draft(
    session: AsyncSession, model: Model, connector: Guarded | None, schema: SchemaService = NO_SCHEMA
) -> DraftCheck:
    """The draft's staged changes, its issues and the database changes publishing would make."""
    draft = await require_draft(session, model)
    active = await active_version(session, model)
    draft_content = await version_content(session, draft)
    active_content = await version_content(session, active) if active else None
    plan = await plan_indexes(draft_content, active_content, connector, schema)
    dropped = [
        Precheck(
            where=f"{s.from_model}.{s.from_type} → {s.to_model}.{s.to_type}",
            rule="stitch",
            count=1,
            refuses=False,
            message=f"The {s.kind.value} stitch {s.from_type} → {s.to_type} is removed: an end leaves {model.name}.",
        )
        for s in await stitches_dropped_by(session, model, draft_content)
    ]
    dropped += await _world_reads_dropped(session, model, flatten(draft_content))
    dropped += shared_uniques(draft_content)
    return DraftCheck(
        number=draft.number,
        staged=diff(active_content, draft_content),
        issues=validate_content(draft_content),
        indexes=plan,
        prechecks=await precheck(draft_content, active_content, plan, connector) + dropped,
    )


def _describe(change: IndexChange) -> str:
    i = change.index
    return f"{change.action} {i.kind.value} on {i.label}({', '.join(i.keys)})"


@feature(PUBLISH)
async def publish(
    session: AsyncSession,
    model: Model,
    connector: Guarded | None,
    *,
    note: str = "",
    publisher_id: uuid.UUID | None = None,
    schema: SchemaService = NO_SCHEMA,
) -> ModelVersion:
    """Make the draft active: database changes first, then the active version retires."""
    draft = await require_draft(session, model)
    active = await active_version(session, model)
    draft_content = await version_content(session, draft)
    issues = validate_content(draft_content)
    if issues:
        raise VersionInvalid(" ".join(i.message for i in issues))
    active_content = await version_content(session, active) if active else None
    if active_content is not None and not diff(active_content, draft_content):
        raise VersionNothingStaged(
            f"v{draft.number} stages nothing against v{active.number}; change something, or discard the draft."
        )
    plan = await plan_indexes(draft_content, active_content, connector, schema)
    refusals = [c.message for c in await precheck(draft_content, active_content, plan, connector) if c.refuses]
    if refusals:
        raise PublishPrecheckFailed(" ".join(refusals) + f" Nothing changed; v{draft.number} stays a draft.")
    if plan.supported and connector is not None:
        changes = [IndexChange(action="create", index=i) for i in plan.create]
        result = await schema.apply(connector, changes)
        if result.failed is not None:
            applied = "; ".join(_describe(c) for c in result.applied) or "nothing"
            raise PublishChangeFailed(
                f"{_describe(result.failed)} failed: {result.error}. Applied before it: {applied}. "
                f"v{draft.number} stays a draft."
            )
    if active is not None:
        active.state = VersionState.RETIRED
        await session.flush()
    draft.state = VersionState.ACTIVE
    draft.note = note
    draft.published_at = utcnow()
    draft.published_by = publisher_id
    await session.flush()
    await remove_dropped_stitches(session, model, draft_content)
    return draft


@feature(REPAIR)
async def repair(
    session: AsyncSession, model: Model, connector: Guarded, schema: SchemaService = NO_SCHEMA
) -> list[IndexInfo]:
    """Create the indexes and constraints the active version declares and the database lacks; return them."""
    active = await active_version(session, model)
    if active is None:
        raise Conflict(f"{model.name} has no active version to repair.")
    content = await version_content(session, active)
    plan = await plan_indexes(content, content, connector, schema)
    if not plan.supported:
        raise ValidationFailed("Invana does not change this database's schema.")
    refusals = [c.message for c in await precheck(content, content, plan, connector) if c.refuses]
    if refusals:
        raise PublishPrecheckFailed(" ".join(refusals) + " Nothing changed.")
    result = await schema.apply(connector, [IndexChange(action="create", index=i) for i in plan.create])
    if result.failed is not None:
        applied = "; ".join(_describe(c) for c in result.applied) or "nothing"
        raise PublishChangeFailed(f"{_describe(result.failed)} failed: {result.error}. Applied before it: {applied}.")
    return [c.index for c in result.applied]


@feature(DROP)
async def drop(
    session: AsyncSession, model: Model, connector: Guarded, name: str, schema: SchemaService = NO_SCHEMA
) -> IndexInfo:
    """Drop the index or constraint ``name`` the database holds on one of the active version's labels; return it."""
    if not schema.manages(connector) or is_read_only(connector):
        raise ValidationFailed("Invana does not change this database's schema.")
    active = await active_version(session, model)
    if active is None:
        raise Conflict(f"{model.name} has no active version.")
    labels = {t.db_label for t in (await version_content(session, active)).node_types}
    index = next((i for i in await connector.indexes() if i.name == name), None)
    if index is None:
        raise NotFound(f"The database has no index or constraint named {name}.")
    if index.label not in labels:
        raise ValidationFailed(f"{name} is on {index.label}, which is not one of {model.name}'s labels.")
    result = await schema.apply(connector, [IndexChange(action="drop", index=index)])
    if result.failed is not None:
        raise PublishChangeFailed(f"{_describe(result.failed)} failed: {result.error}. Nothing was dropped.")
    return index
