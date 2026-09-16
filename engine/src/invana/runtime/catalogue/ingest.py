"""Bound: ``ingest`` — the entries that read a source and decide what may land
(docs/for-developers/orchestration.md §0.6).

This bound was empty until M11, which is why ingestion had nothing to dispatch
through and wrote its own rows instead
(task-model-migration.md §6.2). **The keys are the ones already stored** on
every load's nodes — `validate_records` is not renamed to `import_dataset`
(§6.4).

Reading a folder is `ingest`, not `graph_read`: nothing here touches the bound
database. What lands is `graph_write`, and it is a separate ceiling for exactly
that reason.
"""

from __future__ import annotations

from pathlib import Path

from invana.apps.datasets import bundle, stages
from invana.apps.datasets.importer import DatasetImportError
from invana.runtime.catalogue.contract import Out, RunVars, TaskContext, TaskFailure
from invana.runtime.catalogue.registry import Arg, Bound, Entry, Type, build


def _root(ctx: TaskContext, v: RunVars) -> str:
    """Where the files are — the step's own arg, else what the run was opened on."""
    bound = str((ctx.step.args or {}).get("root") or "")
    if bound:
        return bound
    if v.load is not None and v.load.root:
        return v.load.root
    raise TaskFailure(
        cls="blocked",
        cause="no_source",
        message="This step has no source folder to read.",
        short="no source",
    )


def _load(v: RunVars):
    if v.load is None:
        raise TaskFailure(
            cls="blocked",
            cause="not_a_load",
            message="This step belongs to a load, and this run is not one.",
            short="not a load",
        )
    return v.load


async def check_bundle(ctx: TaskContext, v: RunVars) -> Out:
    """Resolve a bundle's manifest against its files, before anything is written.

    The datasets it returns are what `bundle-import@1` fans out over — the
    manifest already declares which belong together, and asking for a second
    list would be a second source of truth (LD12 · C1).
    """
    root = _root(ctx, v)
    try:
        report = bundle.check(Path(root))
    except bundle.BundleError as exc:
        raise TaskFailure(
            cls="blocked", cause="bad_bundle", message=str(exc), short="bundle rejected", raw=str(exc)
        ) from exc
    datasets = [d.name for d in report.datasets]
    findings = [{"dataset": d.name, "check": f.check, "detail": f.detail} for d in report.datasets for f in d.findings]
    return Out(
        detail=f"{len(datasets)} dataset{'' if len(datasets) == 1 else 's'} · {len(findings)} finding(s)",
        input={"root": root},
        output={"datasets": datasets, "findings": findings, "passed": report.passed},
    )


async def validate_records(ctx: TaskContext, v: RunVars) -> Out:
    """Check every record against the model's published version (LD2).

    Per record, never per file: one bad row does not fail a load, and nothing is
    dropped in silence. The rejections ride the run's report, which
    `import_report` reads and the run detail shows.
    """
    load = _load(v)
    load.root = load.root or _root(ctx, v)
    try:
        out = await stages.validate_records(ctx.db, load=load)
    except DatasetImportError as exc:
        raise TaskFailure(
            cls="blocked", cause="cannot_validate", message=str(exc), short="cannot validate", raw=str(exc)
        ) from exc
    reported = out["reported"]
    return Out(
        detail=f"against {out['model']}@v{out['version']} · {reported} reported",
        input={"root": load.root, "model": out["model"]},
        output=out,
    )


async def snapshot_model(ctx: TaskContext, v: RunVars) -> Out:
    """Record what this load was checked against, and what landed (LD8).

    **It spends `ingest`, not `schema_write`, because it writes no schema.** It
    pins the version this load *validated against* — rather than reading the
    active one again, so a model published mid-load cannot change what the trace
    claims — and writes the dataset's counts. An agent allowed to load may stamp
    what it loaded; changing the model itself is a different ceiling.
    """
    load = _load(v)
    try:
        out = await stages.snapshot_model(ctx.db, load=load)
    except DatasetImportError as exc:
        raise TaskFailure(
            cls="blocked", cause="no_version", message=str(exc), short="no version", raw=str(exc)
        ) from exc
    nodes = sum((load.counts.get("nodes") or {}).values())
    edges = sum((load.counts.get("edges") or {}).values())
    return Out(detail=f"v{out['version']} · {nodes} node(s) / {edges} edge(s)", input={}, output=out)


ENTRIES = build(
    Entry(
        key="check_bundle",
        bound=Bound.ingest,
        run=check_bundle,
        args={"root": Arg(Type.str_)},
        outputs={"datasets": Type.list_, "findings": Type.list_, "passed": Type.bool_},
    ),
    Entry(
        key="snapshot_model",
        bound=Bound.ingest,
        run=snapshot_model,
        args={"model": Arg(Type.str_)},
        outputs={
            "model_id": Type.str_,
            "version_id": Type.str_,
            "version": Type.int_,
            "reported": Type.int_,
            # Declared because a reader consumes it — the same reason
            # `question` and `options` are declared (§ 6.1). It is the grouped
            # report, never the raw rejections: a plan binds what a person can
            # see in the trace.
            "groups": Type.list_,
        },
        requires=("write_graph",),
    ),
    Entry(
        key="validate_records",
        bound=Bound.ingest,
        run=validate_records,
        args={"root": Arg(Type.str_), "model": Arg(Type.str_)},
        outputs={"total": Type.int_, "reported": Type.int_, "model": Type.str_, "version": Type.int_},
    ),
)
