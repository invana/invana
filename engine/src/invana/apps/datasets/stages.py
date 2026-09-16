"""The four stages of a load, each callable on its own.

``dataset-import@1`` is ``validate_records → write_graph → stitch →
snapshot_model`` (`bring-data-in/spec.md` **BD7**), and these are those four.
They were one 263-line function that ran them inline; splitting them is what
lets the catalogue name them and the interpreter walk them, so a load is
dispatched like everything else rather than writing its own rows
(`orchestration.md` § 4.1a).

**Nothing here decides the order.** The plan does. Each stage takes the run's
:class:`~invana.apps.datasets.load.LoadVars`, reads what the stage
before it left there, and leaves what the next one needs — the split described
in `load-data.md` **LD21**: records ride ``LoadVars``, counts and ids ride the
plan.

The prologue (:func:`open_load`) is deliberately **not** a stage (**LD20**). It
decides whether there is anything to run at all — the model exists, it has a
published version, the connection is writable — and a refusal there is a load
that never started, not a load that failed at step one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from invana.apps.datasets import stitches
from invana.apps.datasets.importer import (
    DatasetImportError,
    _read_records,
    _solve_active_stitches,
    _stitch,
    _validate_edges,
    _validate_nodes,
    _write,
    group_report,
)
from invana.apps.datasets.load import LoadVars
from invana.apps.datasets.models import Dataset
from invana.apps.datasets.querysets import DatasetQuerySet
from invana.apps.graphs.managers import GraphManager
from invana.apps.graphs.pool import build_connector
from invana.apps.modeller.store import ModelStore
from invana.apps.modeller.validator import SchemaValidator
from invana.core.settings import settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

_store = ModelStore()
_datasets = DatasetQuerySet()


@dataclass(frozen=True, slots=True)
class Opened:
    """What the prologue settled, before any stage ran."""

    dataset_id: str
    model_id: str
    model_name: str
    version_id: str
    version: int
    storage_uri: str

    def as_params(self, *, root: str) -> dict:
        """The root run's ``params`` — what each stage re-resolves itself from."""
        return {
            "root": root,
            "dataset_id": self.dataset_id,
            "model_id": self.model_id,
            "model": self.model_name,
            "version_id": self.version_id,
            "source": self.storage_uri,
        }


async def open_load(
    session: AsyncSession,
    *,
    graph_id: str,
    name: str,
    path: str | Path,
    model_name: str,
    actor_id: str | None = None,
) -> Opened:
    """Resolve what a load needs before it starts, or refuse it (**LD20**).

    Four refusals, all of them *this load never started*: no such model, no
    published version to validate against, no connection, a read-only one.
    Invana never writes to a read-only database, here as everywhere.
    """
    root = Path(path)

    models = await _store.list_graph_models(session, graph_id=graph_id)
    model = next((m for m in models if m.name.lower() == model_name.lower()), None)
    if model is None:
        known = ", ".join(m.name for m in models) or "none"
        raise DatasetImportError(f"No model named {model_name!r} in this Graph. Models here: {known}.")
    version = await _store.get_active_version(session, model.id)
    if version is None:
        raise DatasetImportError(
            f"{model.name} has no published version. Author and commit the model before importing against it."
        )

    connection = await GraphManager().get_graph_connection(session, graph_id=graph_id)
    if connection is None:
        raise DatasetImportError("Graph has no connection — attach one before importing.")
    if connection.read_only:
        raise DatasetImportError("This connection is marked read-only. Invana never writes to a read-only database.")

    dataset = await _datasets.get_by_name(session, graph_id=graph_id, name=name)
    if dataset is None:
        dataset = await _datasets.add(
            session,
            Dataset(
                graph_id=graph_id,
                name=name,
                storage_uri=f"file://{root.resolve()}",
                created_by_id=actor_id,
            ),
        )
    # A dataset binds to exactly one model (BD2), and a re-import may move it.
    dataset.model_id = model.id
    await session.flush()

    return Opened(
        dataset_id=dataset.id,
        model_id=model.id,
        model_name=model.name,
        version_id=version.id,
        version=version.version,
        storage_uri=dataset.storage_uri,
    )


# ── 1 · validate_records ─────────────────────────────────────────────────────


async def validate_records(session: AsyncSession, *, load: LoadVars) -> dict:
    """Check every record against the model's published version (**LD2**).

    Per record, never per file: one bad row does not fail a load, and no row is
    dropped in silence — every rejection lands in the report with a reason.
    """
    root = Path(load.root)
    model_json_path = root / "model.json"
    # Optional: it carries identity keys, not a schema. Without one, identity
    # falls back to `id`.
    load.model_json = json.loads(model_json_path.read_text()) if model_json_path.is_file() else {}

    node_records = _read_records(root / "nodes")
    edge_records = _read_records(root / "edges")
    load.total = sum(len(r) for r in node_records.values()) + sum(len(r) for r in edge_records.values())

    version = await _store.get_version(session, load.version_id)
    model = await _store.get_graph_model(session, load.model_id)
    if version is None or model is None:
        raise DatasetImportError("The model this load was opened against is gone.")

    validator = SchemaValidator()
    validator.load(version, validation_mode=model.validation_mode)
    known = {nt.name for nt in version.node_types}
    endpoints = {
        et.name: (set(et.source_node_types or []), set(et.target_node_types or [])) for et in version.edge_types
    }

    load.valid_nodes = _validate_nodes(validator, node_records, known, load.report)
    node_ids = {str(rec["id"]) for records in load.valid_nodes.values() for rec in records}
    load.valid_edges, load.deferred = _validate_edges(edge_records, endpoints, node_ids, load.report)

    return {
        "total": load.total,
        "reported": len(load.report),
        "model": model.name,
        "version": version.version,
    }


# ── 2 · write_graph ──────────────────────────────────────────────────────────


async def write_graph(session: AsyncSession, *, graph_id: str, load: LoadVars, run_id: str) -> dict:
    """MERGE what validated, every element stamped with its origin (**LD4**)."""
    connector = await _connector(session, graph_id)
    load.counts, load.written = await _write(
        connector,
        model_id=load.model_id,
        run_id=run_id,
        model_json=load.model_json,
        node_records=load.valid_nodes,
        edge_records=load.valid_edges,
    )
    return {
        "nodes": sum(load.counts["nodes"].values()),
        "edges": sum(load.counts["edges"].values()),
        "written": load.written,
    }


# ── 3 · stitch ───────────────────────────────────────────────────────────────


async def stitch(session: AsyncSession, *, graph_id: str, load: LoadVars, run_id: str) -> dict:
    """Resolve the edges this dataset deferred, then run the Graph's standing rules.

    Two halves, and the second is why this is not just *finish the edges*: a
    stitch is a standing rule, so the records this load wrote are run through
    every **active** stitch in the Graph (**ST47**), scoped by this run's stamp.
    """
    connector = await _connector(session, graph_id)
    resolved, unresolved = await _stitch(
        connector,
        model_id=load.model_id,
        run_id=run_id,
        deferred=load.deferred,
        report=load.report,
    )
    load.counts.setdefault("edges", {})
    load.counts["edges"] = {**load.counts["edges"], **resolved}

    connection = await GraphManager().get_graph_connection(session, graph_id=graph_id)
    stitched = await _solve_active_stitches(
        session,
        connector,
        graph_id=graph_id,
        dataset_id=load.dataset_id,
        model_id=load.model_id,
        run_id=run_id,
        root=Path(load.root),
        connection=connection,
        report=load.report,
    )
    for edge_type, n in stitched.items():
        load.counts["edges"][edge_type] = load.counts["edges"].get(edge_type, 0) + n

    return {
        "resolved": sum(resolved.values()),
        "unresolved": unresolved,
        "stitched": sum(stitched.values()),
    }


# ── 4 · snapshot_model ───────────────────────────────────────────────────────


async def snapshot_model(session: AsyncSession, *, load: LoadVars) -> dict:
    """Record what this load was checked against, and what landed.

    The version is pinned for the load's whole life (**LD8**), so this writes
    down the one it validated against rather than reading the active one again —
    a model published mid-load must not change what the trace claims.
    """
    dataset = await _datasets.get(session, load.dataset_id)
    version = await _store.get_version(session, load.version_id)
    if dataset is None or version is None:
        raise DatasetImportError("The dataset this load was opened against is gone.")
    dataset.record_counts = load.counts
    await session.flush()
    # **What landed includes what did not.** The rejections accumulate across
    # every stage — a bad property is found while validating, an endpoint that
    # resolves nowhere while stitching — so the grouped report is assembled by
    # the step that records the outcome, not by the one that found the first of
    # them. Grouped, because one bad column is one line and not four thousand.
    return {
        "model_id": load.model_id,
        "version_id": load.version_id,
        "version": version.version,
        "reported": len(load.report),
        "groups": group_report(load.report),
    }


async def apply_stitches(session: AsyncSession, *, graph_id: str, root: str) -> dict:
    """Declare every rule ``<root>/stitches.json`` states, **staged** (ST21).

    The store is built here rather than handed in, so the catalogue entry above
    this views one app and spans nothing (the-runtime-package.md § 4).
    """
    applied = await stitches.apply_bundle(session, ModelStore(), graph_id=graph_id, root=Path(root))
    return {
        "declared": applied.declared,
        "already": applied.already,
        "skipped": applied.skipped,
        "passed": applied.passed,
    }


async def commit_stitches(session: AsyncSession, *, graph_id: str) -> dict:
    """Flip the staged set to active and write its edges (ST44)."""
    connector = await _connector(session, graph_id)
    committed = await stitches.commit_stitches(session, graph_id=graph_id, connector=connector)
    return {"written": committed.written, "rejected": committed.rejected}


async def _connector(session: AsyncSession, graph_id: str):
    connection = await GraphManager().get_graph_connection(session, graph_id=graph_id)
    if connection is None:
        raise DatasetImportError("Graph has no connection — attach one before importing.")
    return build_connector(connection, settings.encryption_key)
