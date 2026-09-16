"""Bound: ``graph_write`` — the entries that write to the bound graph database
(docs/for-developers/orchestration.md §0.6).

Empty until M11, which is why every flow that wrote to a graph did so without
passing the catalogue (task-model-migration.md §6.2). **This is the bound that
matters most to ceiling**: an agent allowed `graph_read` and not this one cannot
change the graph, whatever plan it runs.

`write_graph` and `stitch` are the keys already stored on every load's nodes and
are not renamed (§6.4). `bulk_write`, `apply_stitches` and `commit_stitches`
come in with the same slice, because they die with the same `import_jobs` table
and the same `apps/datasets` modules.
"""

from __future__ import annotations

from invana.apps.datasets import stages
from invana.apps.datasets.importer import DatasetImportError
from invana.runtime.catalogue.contract import Out, RunVars, TaskContext, TaskFailure
from invana.runtime.catalogue.registry import Arg, Bound, Entry, Type, build


def _load(v: RunVars):
    if v.load is None:
        raise TaskFailure(
            cls="blocked",
            cause="not_a_load",
            message="This step belongs to a load, and this run is not one.",
            short="not a load",
        )
    return v.load


def _run_id(ctx: TaskContext) -> str:
    """The run whose name goes on every element this step writes (LD4 · §6.6).

    The **root**, not this node: provenance answers *which load wrote this*, and
    a load is the run, not the step inside it.
    """
    return ctx.step.parent_run_id or ctx.step.id


async def write_graph(ctx: TaskContext, v: RunVars) -> Out:
    """MERGE what validated, every element stamped with its origin (LD4).

    Identity-keyed, which is what makes a re-run of the same file update rather
    than duplicate (C8).
    """
    load = _load(v)
    await ctx.progress("writing records")
    try:
        out = await stages.write_graph(ctx.db, graph_id=ctx.step.graph_id, load=load, run_id=_run_id(ctx))
    except DatasetImportError as exc:
        raise TaskFailure(
            cls="blocked", cause="cannot_write", message=str(exc), short="cannot write", raw=str(exc)
        ) from exc
    return Out(
        detail=f"{out['written']} of {load.total} written",
        input={"dataset_id": load.dataset_id},
        output=out,
    )


async def stitch(ctx: TaskContext, v: RunVars) -> Out:
    """Resolve what this dataset deferred, then run the Graph's standing rules (ST47)."""
    load = _load(v)
    await ctx.progress("resolving edges")
    out = await stages.stitch(ctx.db, graph_id=ctx.step.graph_id, load=load, run_id=_run_id(ctx))
    return Out(
        detail=f"{out['resolved']} resolved · {out['unresolved']} unresolved · {out['stitched']} stitched",
        input={"dataset_id": load.dataset_id},
        output=out,
    )


async def apply_stitches(ctx: TaskContext, v: RunVars) -> Out:
    """Declare every rule `<root>/stitches.json` states, **staged** (ST21).

    Staged means the rows exist and nothing a question can reach has changed.
    Writing the edges is `commit_stitches`, and keeping them apart is why a
    declaration can be reviewed before it is true.
    """
    root = str((ctx.step.args or {}).get("root") or (v.load.root if v.load else ""))
    if not root:
        raise TaskFailure(
            cls="blocked", cause="no_source", message="No bundle folder to read rules from.", short="no source"
        )
    out = await stages.apply_stitches(ctx.db, graph_id=ctx.step.graph_id, root=root)
    return Out(
        detail=f"{out['declared']} declared · {out['already']} already · {out['skipped']} skipped",
        input={"root": root},
        output=out,
    )


async def commit_stitches(ctx: TaskContext, v: RunVars) -> Out:
    """Flip the staged set to active and run every stitch in it (ST44)."""
    await ctx.progress("writing stitched edges")
    out = await stages.commit_stitches(ctx.db, graph_id=ctx.step.graph_id)
    return Out(
        detail=f"{out['written']} written · {out['rejected']} rejected",
        input={},
        output=out,
    )


ENTRIES = build(
    Entry(
        key="write_graph",
        bound=Bound.graph_write,
        run=write_graph,
        outputs={"nodes": Type.int_, "edges": Type.int_, "written": Type.int_},
        requires=("validate_records",),
    ),
    Entry(
        key="stitch",
        bound=Bound.graph_write,
        run=stitch,
        outputs={"resolved": Type.int_, "unresolved": Type.int_, "stitched": Type.int_},
        requires=("write_graph",),
    ),
    Entry(
        key="apply_stitches",
        bound=Bound.graph_write,
        run=apply_stitches,
        args={"root": Arg(Type.str_)},
        outputs={"declared": Type.int_, "already": Type.int_, "skipped": Type.int_, "passed": Type.bool_},
    ),
    Entry(
        key="commit_stitches",
        bound=Bound.graph_write,
        run=commit_stitches,
        outputs={"written": Type.int_, "rejected": Type.int_},
        # You commit what was applied. Declared rather than left to the step
        # order, because an ordering nobody stated is a guess — and this one is
        # not: committing a set that was never staged writes edges no rule
        # declared (ST21 · ST44).
        requires=("apply_stitches",),
    ),
)
