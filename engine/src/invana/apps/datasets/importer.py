"""Dataset import (docs/for-developers/modules/bring-data-in/features/load-data.md).

Invana is a **destination**. Something else extracts and transforms; what arrives
here is a folder of records that already conforms to a model somebody authored:

    model.json is *not* read as a schema to create — the dataset names the model
    it conforms to, and the load validates against that model's active version.

The flow, and each step is a row on the run's trace (BD7):

    validate_records → write_graph → stitch → snapshot_model

Four rules this file exists to keep:

- **`--model` is required and names an authored model** (LD1). Nothing is derived
  from the data; a schema nobody chose is not a model.
- **Validation is per record** (LD2). One bad row does not fail a load, and no row
  is ever dropped in silence — every rejection lands in the report with a reason.
- **An edge whose endpoint does not resolve is rejected with both endpoints named**
  (LD7). A dangling edge is never written.
- **Everything written carries provenance** (LD4): the dataset, the record and the
  run that wrote it, stamped on the element itself.

Cypher backends (Neo4j / Memgraph) today: writes are identity-keyed `MERGE`, which
is what makes a re-run of the same file update rather than duplicate (C8).
"""

from __future__ import annotations

import contextlib
import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from invana.apps.datasets.models import Dataset, ImportJob
from invana.apps.datasets.run import open_run_trace
from invana.apps.datasets.stitch_records import load_stitch_rows
from invana.apps.graphs.managers import GraphManager
from invana.apps.graphs.pool import build_connector
from invana.apps.modeller.links import list_links
from invana.apps.modeller.solve import solvable, solve_links
from invana.apps.modeller.store import ModelStore
from invana.apps.modeller.validator import SchemaValidator
from invana.core.events import actions as event_actions
from invana.core.events.models import ActorType
from invana.core.events.services import emit_event
from invana.core.settings import settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from invana.graph.connectors.base.connector import BaseConnector

_DEFAULT_IDENTITY = ["id"]


class DatasetImportError(Exception):
    """Raised when a dataset can't be imported (no such model, no connection, …)."""


# ---------------------------------------------------------------------------
# Reading the folder
# ---------------------------------------------------------------------------


def _read_records(directory: Path) -> dict[str, list[dict]]:
    """Read every <Type>.json in *directory* → {Type: [records]}."""
    out: dict[str, list[dict]] = {}
    if not directory.is_dir():
        return out
    for f in sorted(directory.glob("*.json")):
        out[f.stem] = json.loads(f.read_text())
    return out


def _identity_keys(model_json: dict, type_name: str) -> list[str]:
    """The properties identity is decided by — from the dataset's own declaration.

    Identity comes from the model's keys; the dataset may restate them per type so
    a `MERGE` knows what "the same node" means. Nothing is guessed beyond `id`.
    """
    spec = (model_json.get("nodes", {}) or {}).get(type_name, {}) or {}
    keys = spec.get("identity")
    return list(keys) if keys else list(_DEFAULT_IDENTITY)


# ---------------------------------------------------------------------------
# Cypher helpers
# ---------------------------------------------------------------------------


def _label(name: str) -> str:
    """Backtick-quote a Cypher label/rel-type; reject backticks (injection guard)."""
    if "`" in name:
        raise DatasetImportError(f"Invalid type name: {name!r}")
    return f"`{name}`"


def _provenance(dataset_id: str, record_id: str, run_id: str, file: str) -> dict:
    """What every written element carries back to (LD4).

    **The stamp names the run, not a job.** It was `_inv_job_id` while the run of
    an import was an `import_jobs` row; the record that survives is the TaskRun,
    so the element points at that. Writing a run id under the old key would be a
    value whose meaning moved under a name that still said the old thing — the
    one rename this migration refuses to make quietly
    (task-model-migration § 6.6).
    """
    return {
        "_inv_dataset_id": dataset_id,
        "_inv_record_id": record_id,
        "_inv_run_id": run_id,
        "_inv_file": file,
    }


def _log(logs: list[dict], level: str, stage: str, message: str, task_key: str | None = None) -> None:
    """One journal entry.

    `task_key` is the Task the line belongs to — the same key the run's trace
    gives its steps, so a Gantt row and a log line say the same word for the
    same Task and picking the bar can narrow the log to it (SR15 · SR21). A
    line that belongs to the run rather than to any one Task (`register`,
    `done`) carries `None`, and reads at run level.
    """
    logs.append(
        {
            "ts": datetime.now(UTC).isoformat(),
            "level": level,
            "stage": stage,
            "task_key": task_key,
            "message": message,
        }
    )


# A run streams the journal it is already writing (LD17): every entry a caller sees
# live is the same `stage`/`message` that lands in `job.logs`, so a load read as it
# happens and a load read afterwards tell the same story.
ProgressFn = Callable[[dict], None]

# Records between ticks while writing. Small enough that a slow connection still
# moves on screen, large enough that the callback is not the cost of the load.
TICK_EVERY = 500


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


def group_report(errors: list[dict]) -> list[dict]:
    """Rejections grouped by reason (IW2) — the count is the headline.

    One bad column is one line with a count, not four thousand lines. Each group
    keeps a few sample rows so the exact field is still one click away.
    """
    groups: dict[str, dict[str, Any]] = {}
    for error in errors:
        reason = error.get("rule") or error.get("message") or "unknown"
        group = groups.setdefault(reason, {"reason": reason, "count": 0, "files": Counter(), "samples": []})
        group["count"] += 1
        group["files"][error.get("file", "?")] += 1
        if len(group["samples"]) < 5:
            group["samples"].append(error)
    out = []
    for group in groups.values():
        group["files"] = dict(group["files"])
        out.append(group)
    return sorted(out, key=lambda g: -g["count"])


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _validate_nodes(
    validator: SchemaValidator,
    node_records: dict[str, list[dict]],
    known_types: set[str],
    report: list[dict],
) -> dict[str, list[dict]]:
    valid: dict[str, list[dict]] = {}
    for type_name, records in node_records.items():
        if type_name not in known_types:
            # The whole file is rejected, once, naming the model it was checked
            # against — not one line per record saying the same thing.
            report.append(
                {
                    "file": f"nodes/{type_name}.json",
                    "record_index": None,
                    "record_id": None,
                    "field": None,
                    "rule": "unknown_node_type",
                    "message": f"The model has no node type {type_name!r}.",
                    "count": len(records),
                }
            )
            continue
        kept = []
        for i, rec in enumerate(records):
            errors = validator.validate_vertex_create(type_name, rec.get("properties", {}))
            if errors:
                report.extend(
                    {
                        "file": f"nodes/{type_name}.json",
                        "record_index": i,
                        "record_id": rec.get("id"),
                        "field": getattr(e, "field", None),
                        "rule": "invalid_property",
                        "message": e.message,
                    }
                    for e in errors
                )
            else:
                kept.append(rec)
        valid[type_name] = kept
    return valid


def _validate_edges(
    edge_records: dict[str, list[dict]],
    edge_endpoints: dict[str, tuple[set[str], set[str]]],
    node_ids: set[str],
    report: list[dict],
) -> tuple[dict[str, list[dict]], list[dict]]:
    """Keep edges whose endpoints are in this dataset; defer the rest to stitch.

    An endpoint the dataset does not carry is not yet an error: it may already be
    in the graph, put there by an earlier load or another model (LD7 is about
    endpoints that resolve *nowhere*). Those come back as the deferred list, and
    `stitch` decides.
    """
    valid: dict[str, list[dict]] = {}
    deferred: list[dict] = []
    for type_name, records in edge_records.items():
        if type_name not in edge_endpoints:
            report.append(
                {
                    "file": f"edges/{type_name}.json",
                    "record_index": None,
                    "record_id": None,
                    "field": None,
                    "rule": "unknown_edge_type",
                    "message": f"The model has no edge type {type_name!r}.",
                    "count": len(records),
                }
            )
            continue
        kept = []
        for i, rec in enumerate(records):
            source, target = rec.get("from"), rec.get("to")
            if source in node_ids and target in node_ids:
                kept.append(rec)
            else:
                deferred.append({"type": type_name, "index": i, "record": rec})
        valid[type_name] = kept
    return valid, deferred


# ---------------------------------------------------------------------------
# The import
# ---------------------------------------------------------------------------


async def import_dataset(
    session: AsyncSession,
    *,
    graph_id: str,
    name: str,
    path: str | Path,
    model_name: str,
    actor_id: str | None = None,
    actor_label: str | None = None,
    invocation: str | None = None,
    on_progress: ProgressFn | None = None,
) -> ImportJob:
    """Load the dataset at *path* into *graph_id*, against the model *model_name*.

    The model is authored first and named here (LD1). This never creates one.

    *on_progress* receives the run's journal as it happens (LD17) — one dict per
    stage transition and one every ``TICK_EVERY`` records written, shaped
    ``{"stage", "message", "done", "total"}``. It is advisory: a raising callback
    must not fail a load, so every call is guarded.
    """
    root = Path(path)
    model_json_path = root / "model.json"
    # model.json is optional now: it carries identity keys, not a schema. Without
    # one, identity falls back to `id`.
    model_json = json.loads(model_json_path.read_text()) if model_json_path.is_file() else {}
    node_records = _read_records(root / "nodes")
    edge_records = _read_records(root / "edges")

    store = ModelStore()

    # The model, and the version this run validates against for its whole life (LD8).
    models = await store.list_graph_models(session, graph_id=graph_id)
    model = next((m for m in models if m.name.lower() == model_name.lower()), None)
    if model is None:
        known = ", ".join(m.name for m in models) or "none"
        raise DatasetImportError(f"No model named {model_name!r} in this Graph. Models here: {known}.")
    version = await store.get_active_version(session, model.id)
    if version is None:
        raise DatasetImportError(
            f"{model.name} has no published version. Author and commit the model before importing against it."
        )

    connection = await GraphManager().get_graph_connection(session, graph_id=graph_id)
    if connection is None:
        raise DatasetImportError("Graph has no connection — attach one before importing.")
    if connection.read_only:
        raise DatasetImportError("This connection is marked read-only. Invana never writes to a read-only database.")

    dataset = (
        await session.execute(select(Dataset).where(Dataset.graph_id == graph_id, Dataset.name == name))
    ).scalar_one_or_none()
    if dataset is None:
        dataset = Dataset(
            graph_id=graph_id,
            name=name,
            storage_uri=f"file://{root.resolve()}",
            created_by_id=actor_id,
        )
        session.add(dataset)
        await session.flush()
    dataset.model_id = model.id

    trace = await open_run_trace(
        session,
        graph_id=graph_id,
        dataset_name=name,
        model_name=model.name,
        source=dataset.storage_uri,
        actor_id=actor_id,
    )
    job = ImportJob(
        dataset_id=dataset.id,
        status="running",
        started_at=datetime.now(UTC),
        run_id=trace.run_id,
        model_version_id=version.id,
        # Who ran it, and the command it came from (BD10). The journal reads both
        # back; nothing here guesses at a user it was not given.
        actor_id=actor_id,
        actor_label=actor_label,
        invocation=invocation,
    )
    session.add(job)
    await session.flush()

    report: list[dict] = []
    logs: list[dict] = []
    n_nodes = sum(len(r) for r in node_records.values())
    n_edges = sum(len(r) for r in edge_records.values())
    n_total = n_nodes + n_edges

    def note(level: str, stage: str, message: str, done: int = 0, task_key: str | None = None) -> None:
        """Record a journal entry and hand the same one to *on_progress* (LD17).

        `task_key` is passed rather than read from `trace.running_task()`: a
        Task's line is written *after* `trace.finish`, when nothing is running
        any more, so the trace could only ever answer `None` here.
        """
        _log(logs, level, stage, message, task_key)
        if on_progress is None:
            return
        with contextlib.suppress(Exception):  # a display must never fail a load
            on_progress({"stage": stage, "message": message, "done": done, "total": n_total})

    def tick(stage: str) -> Callable[[int], None]:
        """A per-record counter for the stages that take minutes rather than seconds."""
        if on_progress is None:
            return lambda _done: None

        def _tick(done: int) -> None:
            with contextlib.suppress(Exception):
                on_progress({"stage": stage, "message": "", "done": done, "total": n_total})

        return _tick

    note("info", "register", f"Importing {name!r}: {n_nodes} node + {n_edges} edge record(s)")

    try:
        # 1 · validate_records ------------------------------------------------
        trace.start("validate_records")
        validator = SchemaValidator()
        validator.load(version, validation_mode=model.validation_mode)
        known_node_types = {nt.name for nt in version.node_types}
        edge_endpoints = {
            et.name: (set(et.source_node_types or []), set(et.target_node_types or [])) for et in version.edge_types
        }
        valid_nodes = _validate_nodes(validator, node_records, known_node_types, report)
        node_ids = {str(rec["id"]) for records in valid_nodes.values() for rec in records}
        valid_edges, deferred = _validate_edges(edge_records, edge_endpoints, node_ids, report)
        trace.finish(
            "validate_records",
            detail=f"against {model.name}@v{version.version} · {len(report)} reported",
            output={"model": model.name, "version": version.version, "reported": len(report)},
        )
        note(
            "info",
            "validate",
            f"Validated {n_total} record(s) — {len(report)} reported",
            task_key="validate_records",
        )

        # 2 · write_graph -----------------------------------------------------
        trace.start("write_graph")
        connector = build_connector(connection, settings.encryption_key)
        counts, written = await _write(
            connector,
            dataset_id=dataset.id,
            run_id=trace.run_id,
            model_json=model_json,
            node_records=valid_nodes,
            edge_records=valid_edges,
            on_tick=tick("write"),
        )
        node_n = sum(counts["nodes"].values())
        edge_n = sum(counts["edges"].values())
        trace.finish("write_graph", detail=f"{written} of {n_total} written", output=counts)
        note(
            "info",
            "write",
            f"Wrote {node_n} node(s) / {edge_n} edge(s)",
            done=node_n + edge_n,
            task_key="write_graph",
        )

        # 3 · stitch ----------------------------------------------------------
        trace.start("stitch")
        resolved, unresolved = await _stitch(
            connector,
            dataset_id=dataset.id,
            run_id=trace.run_id,
            deferred=deferred,
            report=report,
            on_tick=tick("stitch"),
        )
        counts["edges"] = {**counts["edges"], **resolved}
        # A stitch is a standing rule, so the records this load just wrote are run
        # through every **active** stitch in the Graph (stitch-models.md ST47). Scoped
        # by this job's provenance stamp, and a MERGE either way (ST49).
        stitched = await _solve_active_stitches(
            session,
            connector,
            graph_id=graph_id,
            dataset_id=dataset.id,
            run_id=trace.run_id,
            root=root,
            connection=connection,
            report=report,
        )
        stitched_n = sum(stitched.values())
        for edge_type, n in stitched.items():
            counts["edges"][edge_type] = counts["edges"].get(edge_type, 0) + n
        trace.finish(
            "stitch",
            detail=f"{sum(resolved.values())} resolved · {unresolved} unresolved · {stitched_n} stitched",
            output={"resolved": resolved, "unresolved": unresolved, "stitched": stitched},
        )
        note(
            "info",
            "stitch",
            f"{sum(resolved.values())} edge(s) resolved, {unresolved} unresolved, "
            f"{stitched_n} written by {len(stitched)} active stitch(es)",
            task_key="stitch",
        )

        # 4 · snapshot_model --------------------------------------------------
        trace.start("snapshot_model")
        trace.finish(
            "snapshot_model",
            detail=f"{model.name}@v{version.version}",
            output={"model_id": model.id, "version_id": version.id, "version": version.version},
        )

        dataset.record_counts = counts
        job.records_total = n_total
        job.records_processed = node_n + edge_n
        job.error_count = sum(e.get("count", 1) for e in report)
        job.report = {"errors": report, "groups": group_report(report)}
        job.status = "succeeded"
        trace.succeeded()
        note("info", "done", "Import succeeded")
    except Exception as exc:  # the run records its own failure rather than raising
        job.status = "failed"
        job.report = {"errors": report, "groups": group_report(report), "fatal": str(exc)}
        # Read before `fail` clears it: the failure belongs to the Task that was
        # in flight, and that is the Gantt row a reader will click.
        failed_task = trace.running_task() or "validate_records"
        trace.fail(failed_task, str(exc))
        trace.stop_remaining()
        trace.failed(str(exc))
        note("error", "failed", str(exc), task_key=failed_task)
    finally:
        job.finished_at = datetime.now(UTC)
        job.logs = logs
        dataset.last_job_id = job.id
        await emit_event(
            session,
            action=event_actions.DATASET_IMPORT,
            target_kind=event_actions.TARGET_DATASET,
            target_id=dataset.id,
            graph_id=graph_id,
            actor_id=actor_id,
            actor_type=None if actor_id else ActorType.system,
            details={
                "name": name,
                "model": model.name,
                "version": version.version,
                "status": job.status,
                "job_id": job.id,
                "run_id": trace.run_id,
                "reported": job.error_count,
            },
        )
        await session.commit()

    return job


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


async def _write(
    connector: BaseConnector,
    *,
    dataset_id: str,
    run_id: str,
    model_json: dict,
    node_records: dict[str, list[dict]],
    edge_records: dict[str, list[dict]],
    on_tick: Callable[[int], None] | None = None,
) -> tuple[dict[str, dict[str, int]], int]:
    """MERGE nodes by identity, then edges between them. Everything stamped (LD4).

    One `MERGE` per record is what makes a re-run update rather than duplicate, and
    it is also why a large dataset takes minutes — so *on_tick* reports the running
    count every ``TICK_EVERY`` records (LD17).
    """
    counts: dict[str, dict[str, int]] = {"nodes": {}, "edges": {}}
    written = 0
    await connector.connect()
    try:
        for type_name, records in node_records.items():
            identity = _identity_keys(model_json, type_name)
            file = f"nodes/{type_name}.json"
            n = 0
            for rec in records:
                props = {"id": rec["id"], **(rec.get("properties", {}) or {})}
                key_frag = ", ".join(f"{k}: $key_{k}" for k in identity)
                query = f"MERGE (n:{_label(type_name)} {{{key_frag}}}) SET n += $props, n += $prov"
                params: dict[str, Any] = {
                    "props": props,
                    "prov": _provenance(dataset_id, str(rec["id"]), run_id, file),
                }
                params.update({f"key_{k}": props.get(k) for k in identity})
                await connector.execute(query, params)
                n += 1
                if on_tick and (written + n) % TICK_EVERY == 0:
                    on_tick(written + n)
            counts["nodes"][type_name] = n
            written += n

        for type_name, records in edge_records.items():
            file = f"edges/{type_name}.json"
            n = 0
            for rec in records:
                query = (
                    "MATCH (a {id: $from_id}), (b {id: $to_id}) "
                    f"MERGE (a)-[r:{_label(type_name)}]->(b) SET r += $props, r += $prov"
                )
                params = {
                    "from_id": rec["from"],
                    "to_id": rec["to"],
                    "props": {**(rec.get("properties", {}) or {})},
                    "prov": _provenance(dataset_id, str(rec.get("id", "")), run_id, file),
                }
                await connector.execute(query, params)
                n += 1
                if on_tick and (written + n) % TICK_EVERY == 0:
                    on_tick(written + n)
            counts["edges"][type_name] = n
            written += n
    finally:
        await connector.disconnect()
    return counts, written


async def _solve_active_stitches(
    session: AsyncSession,
    connector: BaseConnector,
    *,
    graph_id: str,
    dataset_id: str,
    run_id: str,
    root: Path,
    connection,
    report: list[dict],
) -> dict[str, int]:
    """Run the Graph's active stitches against this load (ST47, ST51).

    Two halves, both scoped to this dataset: every keyed stitch is solved over the
    records this import just wrote, and any stitch whose rows *this* dataset ships
    is loaded from `stitches/<EDGE_TYPE>.json` (LD19). Staged stitches are left
    alone — nothing outside the union may write to the graph — and a read-only
    connection writes nothing at all, here as everywhere.
    """
    if connection.read_only:
        return {}
    active = await list_links(session, graph_id, status="active")
    joined = [link for link in active if solvable(link)]
    supplied = [link for link in active if link.dataset_id == dataset_id and link.edge_type]
    if not joined and not supplied:
        return {}

    written: dict[str, int] = {}
    await connector.connect()
    try:
        for solved in await solve_links(connector, joined, run_id=run_id):
            if solved.written:
                written[solved.edge_type] = written.get(solved.edge_type, 0) + solved.written
        for link in supplied:
            loaded = await load_stitch_rows(connector, link, root=root, dataset_id=dataset_id)
            if loaded.written:
                written[loaded.edge_type] = written.get(loaded.edge_type, 0) + loaded.written
            report.extend(loaded.report)
    finally:
        await connector.disconnect()
    return written


async def _stitch(
    connector: BaseConnector,
    *,
    dataset_id: str,
    run_id: str,
    deferred: list[dict],
    report: list[dict],
    on_tick: Callable[[int], None] | None = None,
) -> tuple[dict[str, int], int]:
    """Resolve edges whose endpoints were not in this dataset.

    An endpoint already in the graph resolves; one that resolves nowhere is
    rejected **naming both endpoints** (LD7), never written as a dangle.
    """
    resolved: dict[str, int] = {}
    unresolved = 0
    if not deferred:
        return resolved, unresolved

    await connector.connect()
    try:
        for seen, item in enumerate(deferred, start=1):
            if on_tick and seen % TICK_EVERY == 0:
                on_tick(seen)
            rec = item["record"]
            type_name = item["type"]
            query = (
                "MATCH (a {id: $from_id}), (b {id: $to_id}) "
                f"MERGE (a)-[r:{_label(type_name)}]->(b) SET r += $props, r += $prov "
                "RETURN 1 AS ok"
            )
            params = {
                "from_id": rec.get("from"),
                "to_id": rec.get("to"),
                "props": {**(rec.get("properties", {}) or {})},
                "prov": _provenance(dataset_id, str(rec.get("id", "")), run_id, f"edges/{type_name}.json"),
            }
            result = await connector.execute(query, params)
            rows = getattr(result, "records", None) or getattr(result, "rows", None) or []
            if rows:
                resolved[type_name] = resolved.get(type_name, 0) + 1
            else:
                unresolved += 1
                report.append(
                    {
                        "file": f"edges/{type_name}.json",
                        "record_index": item["index"],
                        "record_id": rec.get("id"),
                        "field": None,
                        "rule": "unresolved_endpoint",
                        "message": (
                            f"{type_name}: neither this dataset nor the graph holds "
                            f"{rec.get('from')!r} → {rec.get('to')!r}."
                        ),
                    }
                )
    finally:
        await connector.disconnect()
    return resolved, unresolved
