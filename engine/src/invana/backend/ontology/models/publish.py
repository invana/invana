"""Publishing a draft: its database changes first, then its state.

A node type property asks for an index (``index``) or a uniqueness constraint
(``unique``, and every ``key``). Publishing creates what the draft asks for and
the database lacks; dropping what the active version asked for and the draft no
longer does is opt-in. The version goes active only when every change
succeeds; when one fails it stays a draft and the error says what was applied.
On a connector without the ``indexes`` capability nothing in the database
changes and the indexes stay declared::

    check = await check_draft(session, model, connector)     # staged diff, issues, index changes
    version = await publish(session, model, connector, note="…", drop_undeclared=False, publisher_id=user.id)
"""

import uuid

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.sources.graph.base import GraphConnector, IndexChange, IndexInfo, IndexKind
from invana.backend.core.db import utcnow
from invana.backend.ontology.errors import PublishChangeFailed, VersionInvalid
from invana.backend.ontology.models.base import Content, IndexChoice, Model, ModelVersion, VersionState
from invana.backend.ontology.models.diff import Change, diff
from invana.backend.ontology.models.store import active_version, require_draft, version_content
from invana.backend.ontology.models.validate import Issue, validate_content


class IndexPlan(BaseModel):
    """What publishing the draft would change in the database."""

    supported: bool  # false: the connector cannot manage indexes, so nothing changes
    create: list[IndexInfo] = []
    drop: list[IndexInfo] = []  # asked for by the active version, no longer by the draft, present in the database


class DraftCheck(BaseModel):
    """Everything a person sees before publishing a draft."""

    number: int
    staged: list[Change]
    issues: list[Issue]
    indexes: IndexPlan


def wanted_indexes(content: Content) -> set[IndexInfo]:
    """The indexes and uniqueness constraints ``content``'s node types ask for."""
    wanted: set[IndexInfo] = set()
    for t in content.node_types:
        for p in t.properties:
            unique = p.key or p.unique
            if unique:
                wanted.add(IndexInfo(label=t.db_label, keys=(p.db_key,), kind=IndexKind.UNIQUE))
            # A uniqueness constraint is backed by a range index of its own; a second one is refused.
            if p.index is not IndexChoice.NONE and not (unique and p.index is IndexChoice.RANGE):
                wanted.add(IndexInfo(label=t.db_label, keys=(p.db_key,), kind=IndexKind(p.index.value)))
    return wanted


async def plan_indexes(draft: Content, active: Content | None, connector: GraphConnector | None) -> IndexPlan:
    """Compare what the draft asks for with what the database holds."""
    if connector is None:
        return IndexPlan(supported=False)
    present = {i.target: i for i in await connector.indexes()}
    wanted = wanted_indexes(draft)
    wanted_targets = {i.target for i in wanted}
    before = wanted_indexes(active) if active else set()
    return IndexPlan(
        supported=True,
        create=sorted((i for i in wanted if i.target not in present), key=lambda i: i.default_name()),
        drop=sorted(
            (present[i.target] for i in before if i.target not in wanted_targets and i.target in present),
            key=lambda i: i.default_name(),
        ),
    )


async def check_draft(session: AsyncSession, model: Model, connector: GraphConnector | None) -> DraftCheck:
    """The draft's staged changes, its issues and the database changes publishing would make."""
    draft = await require_draft(session, model)
    active = await active_version(session, model)
    draft_content = await version_content(session, draft)
    active_content = await version_content(session, active) if active else None
    return DraftCheck(
        number=draft.number,
        staged=diff(active_content, draft_content),
        issues=validate_content(draft_content),
        indexes=await plan_indexes(draft_content, active_content, connector),
    )


def _describe(change: IndexChange) -> str:
    i = change.index
    return f"{change.action} {i.kind.value} on {i.label}({', '.join(i.keys)})"


async def publish(
    session: AsyncSession,
    model: Model,
    connector: GraphConnector | None,
    *,
    note: str = "",
    drop_undeclared: bool = False,
    publisher_id: uuid.UUID | None = None,
) -> ModelVersion:
    """Make the draft active: database changes first, then the active version retires."""
    draft = await require_draft(session, model)
    active = await active_version(session, model)
    draft_content = await version_content(session, draft)
    issues = validate_content(draft_content)
    if issues:
        raise VersionInvalid(" ".join(i.message for i in issues))
    plan = await plan_indexes(draft_content, await version_content(session, active) if active else None, connector)
    if plan.supported and connector is not None:
        changes = [IndexChange(action="create", index=i) for i in plan.create]
        if drop_undeclared:
            changes += [IndexChange(action="drop", index=i) for i in plan.drop]
        result = await connector.apply_index_changes(changes)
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
    return draft
