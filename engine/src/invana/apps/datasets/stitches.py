"""Declare a bundle's stitches against a Graph (stitch-models.md ST39-ST43).

`stitches.json` states the rules between a bundle's datasets, and
`invana datasets check` resolves them against the files (load-data.md LD12). This is
the other half: the same manifest, declared against a Graph, so the rules exist once.

Nothing is inferred here (ST1). Each rule is resolved to two **published versions**
(ST40) and handed to `modeller.links.declare`, which is the same function the route
calls — one path into `model_links`, whoever walks it. Every declaration lands
**staged** (ST21); committing is its own action.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select

from invana.apps.datasets.bundle import Rule, read_manifest
from invana.apps.datasets.models import Dataset
from invana.apps.datasets.stitch_records import Loaded, dataset_root, load_stitch_rows
from invana.apps.modeller import links as link_service
from invana.apps.modeller.links import LinkRefused
from invana.apps.modeller.solve import Solved, solvable, solve_links

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from invana.apps.modeller.models import GraphModel, GraphVersion
    from invana.apps.modeller.store import ModelStore


class Unresolvable(Exception):
    """A rule that cannot be declared yet, in the words the reader can act on."""


@dataclass
class Side:
    """What a manifest's `<dataset>:` resolved to in this Graph."""

    dataset: str
    model: str
    version_id: str
    version: str


@dataclass
class Outcome:
    """One rule, and what became of it."""

    rule: Rule
    #: `planned` · `declared` · `already` · `skipped`
    status: str
    detail: str = ""
    source: Side | None = None
    target: Side | None = None
    link_id: str | None = None

    @property
    def blocked(self) -> bool:
        """Skipped is the only outcome a pipeline should stop for (ST41)."""
        return self.status == "skipped"


@dataclass
class Applied:
    """The run: every rule's outcome, and whether the staged set was committed."""

    name: str
    outcomes: list[Outcome] = field(default_factory=list)
    committed: int = 0
    #: What committing wrote, and each stitch's own result (ST44).
    written: int = 0
    solved: list = field(default_factory=list)
    dry_run: bool = False

    @property
    def declared(self) -> int:
        return sum(1 for o in self.outcomes if o.status in ("declared", "planned"))

    @property
    def already(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "already")

    @property
    def skipped(self) -> int:
        return sum(1 for o in self.outcomes if o.blocked)

    @property
    def passed(self) -> bool:
        return not any(o.blocked for o in self.outcomes)


# ---------------------------------------------------------------------------
# Resolving a dataset to a published version (ST40)
# ---------------------------------------------------------------------------


def _artefact_identity(root: Path, dataset: str) -> tuple[str | None, str | None]:
    """The `package_id` and name the dataset's own `graph-model.json` carries."""
    path = root / dataset / "graph-model.json"
    if not path.is_file():
        return None, None
    try:
        artefact = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None
    return artefact.get("package_id"), artefact.get("name")


async def _model_for(
    session: AsyncSession,
    store: ModelStore,
    *,
    graph_id: str,
    root: Path,
    dataset: str,
) -> GraphModel:
    """Package first, then the local name, then the Dataset row of that name (ST40)."""
    package_id, name = _artefact_identity(root, dataset)
    models = await store.list_graph_models(session, graph_id)

    if package_id:
        by_package = next((m for m in models if m.package_id == package_id), None)
        if by_package is not None:
            return by_package
    if name:
        by_name = next((m for m in models if m.name.lower() == name.lower()), None)
        if by_name is not None:
            return by_name

    row = await _dataset_row(session, graph_id=graph_id, name=dataset)
    if row is not None and row.model_id:
        by_dataset = next((m for m in models if m.id == row.model_id), None)
        if by_dataset is not None:
            return by_dataset

    wanted = name or dataset
    known = ", ".join(m.name for m in models) or "none"
    raise Unresolvable(f"no model {wanted!r} in this Graph — models here: {known}")


async def _published_version(session: AsyncSession, store: ModelStore, model: GraphModel) -> GraphVersion:
    """The active version, or the newest published one. A draft cannot be stitched (ST8)."""
    active = await store.get_active_version(session, model.id)
    if active is not None:
        return active
    published = [v for v in await store.list_versions(session, model.id) if v.status != "draft"]
    if not published:
        raise Unresolvable(f"{model.name} has no published version — publish it in Studio first")
    version = await store.get_version(session, published[-1].id)
    if version is None:  # pragma: no cover — the row was listed a line ago
        raise Unresolvable(f"{model.name} has no published version — publish it in Studio first")
    return version


async def _dataset_row(session: AsyncSession, *, graph_id: str, name: str) -> Dataset | None:
    stmt = select(Dataset).where(Dataset.graph_id == graph_id, Dataset.name == name)
    return (await session.execute(stmt)).scalar_one_or_none()


async def _side(
    session: AsyncSession,
    store: ModelStore,
    *,
    graph_id: str,
    root: Path,
    dataset: str,
    type_name: str,
    cache: dict[str, Side],
) -> Side:
    if dataset not in cache:
        model = await _model_for(session, store, graph_id=graph_id, root=root, dataset=dataset)
        version = await _published_version(session, store, model)
        cache[dataset] = Side(dataset=dataset, model=model.name, version_id=version.id, version=version.version)
    side = cache[dataset]
    version = await store.get_version(session, side.version_id)
    if version is None or not any(nt.name == type_name for nt in version.node_types):
        raise Unresolvable(f"{side.model} {side.version} has no node type {type_name!r}")
    return side


# ---------------------------------------------------------------------------
# Applying
# ---------------------------------------------------------------------------


def _same_pair(link, *, kind: str, source: Side, source_type: str, target: Side, target_type: str, edge: str | None):
    return (
        link.kind == kind
        and link.source_version_id == source.version_id
        and link.source_type == source_type
        and link.target_version_id == target.version_id
        and link.target_type == target_type
        and link.edge_type == edge
    )


async def apply_bundle(
    session: AsyncSession,
    store: ModelStore,
    *,
    graph_id: str,
    root: Path,
    dry_run: bool = False,
) -> Applied:
    """Declare every rule `<root>/stitches.json` states, staged (ST21).

    Committing is its own action, because committing writes edges (ST44) and this
    function never opens the graph database.

    A rule already declared is reported, never declared twice (ST41), and a rule
    that cannot be resolved is skipped with the reason rather than failing the run
    at the first one — a manifest is read as a whole.
    """
    root = Path(root).resolve()
    manifest = read_manifest(root)
    run = Applied(name=manifest.name, dry_run=dry_run)
    cache: dict[str, Side] = {}
    existing = await link_service.list_links(session, graph_id)

    for rule in manifest.rules:
        try:
            source = await _side(
                session,
                store,
                graph_id=graph_id,
                root=root,
                dataset=rule.source_dataset,
                type_name=rule.source_type,
                cache=cache,
            )
            target = await _side(
                session,
                store,
                graph_id=graph_id,
                root=root,
                dataset=rule.target_dataset,
                type_name=rule.target_type,
                cache=cache,
            )
        except Unresolvable as exc:
            run.outcomes.append(Outcome(rule=rule, status="skipped", detail=str(exc)))
            continue

        # Endpoints are rows, not a key pair (ST42) — the dataset that ships the file.
        dataset_id: str | None = None
        if rule.dataset:
            row = await _dataset_row(session, graph_id=graph_id, name=rule.source_dataset)
            if row is None:
                run.outcomes.append(
                    Outcome(
                        rule=rule,
                        status="skipped",
                        detail=(
                            f"{rule.dataset} arrives with dataset {rule.source_dataset!r}, "
                            "which this Graph has not imported"
                        ),
                        source=source,
                        target=target,
                    )
                )
                continue
            dataset_id = row.id

        already = next(
            (
                link
                for link in existing
                if _same_pair(
                    link,
                    kind=rule.kind,
                    source=source,
                    source_type=rule.source_type,
                    target=target,
                    target_type=rule.target_type,
                    edge=rule.edge_type,
                )
            ),
            None,
        )
        if already is not None:
            run.outcomes.append(
                Outcome(
                    rule=rule, status="already", detail=already.status, source=source, target=target, link_id=already.id
                )
            )
            continue

        if dry_run:
            run.outcomes.append(Outcome(rule=rule, status="planned", source=source, target=target))
            continue

        try:
            link = await link_service.declare(
                session,
                store,
                graph_id=graph_id,
                kind=rule.kind,
                source_version_id=source.version_id,
                source_type=rule.source_type,
                target_version_id=target.version_id,
                target_type=rule.target_type,
                # A dataset supplies the endpoints or the keys do, never both (ST27).
                source_property=None if dataset_id else rule.source_property,
                target_property=None if dataset_id else rule.target_property,
                identity_match=rule.identity_match,
                edge_type=rule.edge_type,
                dataset_id=dataset_id,
                description=f"from the {manifest.name} bundle ({rule.id})",
            )
        except LinkRefused as exc:
            detail = ", ".join(f"{k}={v}" for k, v in exc.detail.items())
            run.outcomes.append(
                Outcome(rule=rule, status="skipped", detail=f"{exc.error} ({detail})", source=source, target=target)
            )
            continue

        existing.append(link)
        run.outcomes.append(Outcome(rule=rule, status="declared", source=source, target=target, link_id=link.id))

    return run


# ---------------------------------------------------------------------------
# Committing — the one path, whoever pressed it
# ---------------------------------------------------------------------------


@dataclass
class Committed:
    """A commit: the rows flipped, what the join wrote, and what the rows loaded."""

    links: list = field(default_factory=list)
    solved: list[Solved] = field(default_factory=list)
    loaded: list[Loaded] = field(default_factory=list)

    @property
    def written(self) -> int:
        return sum(s.written for s in self.solved) + sum(loaded.written for loaded in self.loaded)

    @property
    def rejected(self) -> int:
        return sum(loaded.rejected for loaded in self.loaded)


async def commit_stitches(session: AsyncSession, *, graph_id: str, connector) -> Committed:
    """Flip the staged set to active and run every stitch in it (ST21, ST44, ST51).

    Two kinds of run, one action: a keyed rule joins its two keys, and a rule whose
    endpoints are rows loads them from the dataset that ships them. The Stitches
    drawer and `invana stitches commit` both come through here, so a commit cannot
    mean two different things.
    """
    committed = await link_service.commit_staged(session, graph_id)
    if not committed:
        return Committed()

    run = Committed(links=committed)
    await connector.connect()
    try:
        run.solved = await solve_links(connector, [link for link in committed if solvable(link)])
        for link in committed:
            if not link.dataset_id:
                continue
            dataset = await session.get(Dataset, link.dataset_id)
            if dataset is None:
                run.loaded.append(
                    Loaded(link_id=link.id, edge_type=link.edge_type or "", skipped="its dataset is gone")
                )
                continue
            run.loaded.append(
                await load_stitch_rows(
                    connector,
                    link,
                    root=dataset_root(dataset.storage_uri),
                    dataset_id=dataset.id,
                )
            )
    finally:
        await connector.disconnect()
    return run
