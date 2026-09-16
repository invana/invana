"""`invana datasets ...` — dataset ingestion (docs/for-developers/modules/bring-data-in/features/load-data.md)."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import click

from invana.apps.datasets.importer import DatasetImportError, import_dataset
from invana.apps.graphs.querysets import GraphQuerySet

# A run trace opens a `Thought`, whose `message_id` points at `session_messages`
# (run/models.py). The server imports every model at startup, so the mapper can
# resolve that foreign key; a CLI process imports only what it names, so without this
# the first flush raises NoReferencedTableError and no dataset can be imported at all.
from invana.apps.sessions.models import SessionMessage  # noqa: F401
from invana.cli.principal import invocation, shell_label
from invana.core.auth.querysets import UserQuerySet
from invana.core.db import create_db_engine, create_session_factory


@click.group("datasets")
def datasets_cmd() -> None:
    """Dataset ingestion."""


def _progress_renderer():
    """Render a run's journal as it arrives (LD17).

    Everything goes to **stderr**, so `stdout` stays the summary a pipe parses.
    On a tty that is one rewriting counter; redirected, it is one line per stage —
    a log file should not collect ten thousand carriage returns.
    """
    tty = sys.stderr.isatty()
    last = 0.0
    width = 0

    def render(event: dict) -> None:
        nonlocal last, width
        stage, message, done, total = (
            event["stage"],
            event["message"],
            event["done"],
            event["total"],
        )
        if not tty:
            # A tick carries no message; only stage transitions are worth a line here.
            if message:
                click.echo(f"  {stage:<9} {message}", err=True)
            return

        now = time.monotonic()
        # Redraw at most ~8 times a second: past that the terminal is the bottleneck, not the load.
        if not message and now - last < 0.12:
            return
        last = now
        counted = f"{done}/{total}" if total else ""
        pct = f" {100 * done // total:>3}%" if total and done else ""
        line = f"  {stage:<9} {message or counted}{'' if message else pct}"
        # Pad over whatever the previous, longer line left behind.
        click.echo(line.ljust(width) + "\r", nl=False, err=True)
        width = max(width, len(line))
        if message:
            click.echo("", err=True)  # a stage transition keeps its line
            width = 0

    return render


@datasets_cmd.command("import")
@click.option("--graph", "graph_ref", required=True, help="Target graph as <username>/<slug>.")
@click.option("--name", required=True, help="Dataset name.")
@click.option(
    "--model",
    "model_name",
    required=True,
    help="The authored model this dataset conforms to. Nothing is inferred.",
)
@click.option(
    "--path",
    "path",
    required=True,
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    help="Dataset directory (nodes/ + edges/, and an optional model.json for identity keys).",
)
@click.option(
    "--user",
    "user_ref",
    default=None,
    help="Attribute the run to this user (username or email). Without it, the run is labelled with the shell.",
)
@click.option(
    "--max-rejected",
    "max_rejected",
    type=int,
    default=None,
    help="Exit non-zero when more than this many records are reported — for a scheduler to branch on.",
)
def import_cmd(
    graph_ref: str,
    name: str,
    model_name: str,
    path: str,
    user_ref: str | None,
    max_rejected: int | None,
) -> None:
    """Validate a dataset against its model, write it with provenance, and report what was not.

    The model is authored first and named here: `--model` is required and nothing
    is derived from the data (docs/for-developers/modules/bring-data-in/features/load-data.md LD1).
    """
    asyncio.run(_run_import(graph_ref, name, model_name, path, user_ref, max_rejected))


async def _run_import(
    graph_ref: str,
    name: str,
    model_name: str,
    path: str,
    user_ref: str | None,
    max_rejected: int | None,
) -> None:
    if "/" not in graph_ref:
        raise click.UsageError("--graph must be <username>/<slug>.")
    username, slug = graph_ref.split("/", 1)

    engine = await create_db_engine()
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            graph = await GraphQuerySet().get_by_owner_username_and_slug(session, owner_username=username, slug=slug)
            if graph is None:
                raise click.UsageError(f"Graph {graph_ref!r} not found.")

            actor_id: str | None = None
            actor_label = shell_label()
            if user_ref:
                actor = await UserQuerySet().get_by_username_or_email(session, user_ref)
                if actor is None:
                    raise click.UsageError(f"No user {user_ref!r}.")
                actor_id, actor_label = actor.id, actor.username

            try:
                job = await import_dataset(
                    session,
                    graph_id=graph.id,
                    name=name,
                    path=path,
                    model_name=model_name,
                    actor_id=actor_id,
                    actor_label=actor_label,
                    invocation=invocation(),
                    on_progress=_progress_renderer(),
                )
            except DatasetImportError as exc:
                raise click.ClickException(str(exc)) from exc

            status = job.status
            processed, total, errors = job.records_processed, job.records_total, job.error_count
            report = job.report or {}
            run_id = job.run_id

        click.echo(f"Import {status}: {processed}/{total} records written, {errors} reported.")
        if run_id:
            click.echo(f"  run {run_id}")
        # Grouped by reason: one bad column is one line, not four thousand.
        for group in (report.get("groups") or [])[:10]:
            files = ", ".join(f"{f} x{n}" for f, n in (group.get("files") or {}).items())
            click.echo(f"  {group['count']:>6}  {group['reason']}  ({files})")
            for sample in group.get("samples", [])[:2]:
                click.echo(f"          {sample.get('message')}")
        if report.get("fatal"):
            raise click.ClickException(report["fatal"])
        # An exit code a DAG can branch on (C1).
        if max_rejected is not None and errors > max_rejected:
            raise SystemExit(2)
    finally:
        await engine.dispose()


@datasets_cmd.command("check")
@click.argument("path", type=click.Path(exists=True, file_okay=False))
@click.option("--json", "as_json", is_flag=True, help="Emit the report as JSON.")
def check_cmd(path: str, as_json: bool) -> None:
    """Resolve a bundle's declared stitches against the files on disk.

    A preflight (load-data.md LD12): it reads `stitches.json` and the datasets beside it,
    and never opens a Graph, a connection or a database. Nothing is declared here —
    declaring a stitch is Studio and the API.

    Exits non-zero when a rule resolves nothing, or when a rule that did not declare
    itself `partial` leaves values unresolved.
    """
    from invana.apps.datasets.bundle import BundleError, check

    try:
        report = check(Path(path))
    except BundleError as exc:
        raise click.ClickException(str(exc)) from exc

    manifest, results = report.manifest, report.rules

    if as_json:
        click.echo(
            json.dumps(
                {
                    "name": manifest.name,
                    "datasets": [
                        {
                            "name": d.name,
                            "nodes": d.nodes,
                            "edges": d.edges,
                            "deferred": d.deferred,
                            "passed": d.passed,
                            "error": d.error,
                            "findings": [
                                {"check": f.check, "detail": f.detail, "count": f.count, "samples": f.samples}
                                for f in d.findings
                            ],
                        }
                        for d in report.datasets
                    ],
                    "passed": report.passed,
                    "rules": [
                        {
                            "id": r.rule.id,
                            "kind": r.rule.kind,
                            "rule": r.rule.describe(),
                            "resolved": r.resolved,
                            "total": r.total,
                            "rows": r.rows,
                            "unresolved": r.unresolved[:25],
                            "passed": r.passed,
                            "error": r.error,
                        }
                        for r in results
                    ],
                },
                indent=2,
            )
        )
    else:
        click.echo(f"\n{manifest.name} — {len(manifest.datasets)} datasets, {len(results)} rules\n")

        # Structure first, then the joins (LD15).
        click.echo("  datasets")
        for d in report.datasets:
            if d.error:
                click.echo(f"  FAIL {d.name:<57} {d.error}")
                continue
            counted = f"{d.nodes} nodes, {d.edges} edges"
            note = f"  {d.deferred} endpoints deferred" if d.deferred else ""
            click.echo(f"  {'ok  ' if d.passed else 'FAIL'} {d.name:<57} {counted}{note}")
            for finding in d.findings:
                click.echo(f"       {finding.check}: {finding.count} {finding.detail}")
                for sample in finding.samples:
                    click.echo(f"         · {sample}")

        section = None
        for r in results:
            heading = "anchors" if r.rule.kind == "anchor" else "relationships"
            if heading != section:
                section = heading
                click.echo(f"  {heading}")
            if r.error:
                click.echo(f"  FAIL {r.rule.id:<4} {r.rule.describe()}")
                click.echo(f"       {r.error}")
                continue
            match = "  (ci)" if r.rule.identity_match == "case_insensitive" else ""
            mark = "ok  " if r.passed else "FAIL"
            counted = f"{r.resolved}/{r.total} keys" if r.countable else "no records to count"
            click.echo(f"  {mark} {r.rule.id:<4} {r.rule.describe() + match:<52} {counted:>20}  {r.rows:>5} rows")
            if r.unresolved:
                what = "overlap only" if r.rule.partial else "unresolved"
                shown = ", ".join(r.unresolved[:6])
                click.echo(f"       {what}: {shown}{' …' if len(r.unresolved) > 6 else ''}")

        ok_datasets = sum(1 for d in report.datasets if d.passed)
        ok_rules = sum(1 for r in results if r.passed)
        click.echo(
            f"\n{len(report.datasets)} datasets, {ok_datasets} clean · {len(results)} rules, {ok_rules} resolve."
        )

    # A structural failure counts as much as a rule that does not resolve (LD15) — an exit
    # code that ignored half the report would pass a broken bundle through CI.
    if not report.passed:
        raise SystemExit(1)


# ---------------------------------------------------------------------------
# Restamping provenance
# ---------------------------------------------------------------------------

#: What the importer used to stamp, and what it stamps now (§ 6.6). The value is
#: not the same value — a job id is not a run id — so this remaps through
#: ``import_jobs.run_id`` rather than renaming the key in place.
_OLD_STAMP = "_inv_job_id"
_NEW_STAMP = "_inv_run_id"

_RESTAMP = (
    f"MATCH (n) WHERE n.`{_OLD_STAMP}` = $old_id "
    f"SET n.`{_NEW_STAMP}` = $new_id REMOVE n.`{_OLD_STAMP}` RETURN count(n) AS c"
)

_RESTAMP_EDGES = (
    f"MATCH ()-[r]->() WHERE r.`{_OLD_STAMP}` = $old_id "
    f"SET r.`{_NEW_STAMP}` = $new_id REMOVE r.`{_OLD_STAMP}` RETURN count(r) AS c"
)

_STRANDED = f"MATCH (n) WHERE n.`{_OLD_STAMP}` IS NOT NULL RETURN count(n) AS c"
_STRANDED_EDGES = f"MATCH ()-[r]->() WHERE r.`{_OLD_STAMP}` IS NOT NULL RETURN count(r) AS c"


def _count(result) -> int:
    records = getattr(result, "records", None) or []
    return int(records[0]["c"]) if records else 0


@datasets_cmd.command("restamp")
@click.option("--graph", "graph_ref", required=True, help="Target graph as <username>/<slug>.")
@click.option("--apply", "apply_", is_flag=True, help="Write the changes. Without it, this only reports.")
def restamp_cmd(graph_ref: str, apply_: bool) -> None:
    """Point every loaded element at the run that wrote it.

    Everything a load writes carries provenance (LD4), and the id in it used to
    be an `import_jobs` row. That table goes; the TaskRun stays. **The value
    changes with the name** — a job id is not a run id — so this remaps each
    element through `import_jobs.run_id` rather than renaming the key in place.

    Idempotent: an element carrying the new stamp is not matched again. Run it
    once per Graph after upgrading; until it runs, a load-scoped stitch solve
    matches nothing on data loaded before the upgrade, and the inspector reports
    no run for a record it can otherwise resolve.
    """
    from invana.apps.datasets.querysets import ImportJobQuerySet
    from invana.apps.graphs.managers import GraphManager
    from invana.apps.graphs.pool import build_connector
    from invana.core.settings import settings

    async def work() -> None:
        if "/" not in graph_ref:
            raise click.UsageError("--graph must be <username>/<slug>.")
        username, slug = graph_ref.split("/", 1)
        engine = await create_db_engine()
        factory = create_session_factory(engine)
        try:
            async with factory() as session:
                graph = await GraphQuerySet().get_by_owner_username_and_slug(
                    session, owner_username=username, slug=slug
                )
                if graph is None:
                    raise click.UsageError(f"Graph {graph_ref!r} not found.")
                connection = await GraphManager().get_graph_connection(session, graph_id=graph.id)
                if connection is None:
                    raise click.ClickException("This Graph has no connection.")
                if apply_ and connection.read_only:
                    raise click.ClickException("This connection is read-only, and restamping writes properties.")

                pairs = await ImportJobQuerySet().run_ids_for_graph(session, graph_id=graph.id)
                if not pairs:
                    click.echo("No loads to restamp.")
                    return

                connector = build_connector(connection, settings.encryption_key)
                await connector.connect()
                try:
                    nodes = edges = 0
                    for job_id, run_id in pairs:
                        if not apply_:
                            continue
                        nodes += _count(await connector.execute(_RESTAMP, {"old_id": job_id, "new_id": run_id}))
                        edges += _count(await connector.execute(_RESTAMP_EDGES, {"old_id": job_id, "new_id": run_id}))
                    left = _count(await connector.execute(_STRANDED))
                    left_edges = _count(await connector.execute(_STRANDED_EDGES))
                finally:
                    await connector.disconnect()

                if not apply_:
                    click.echo(f"{len(pairs)} load(s) mappable · {left} node(s) and {left_edges} edge(s) still stamped")
                    click.echo("Nothing written. Re-run with --apply.")
                    return
                click.echo(f"Restamped {nodes} node(s) and {edges} edge(s) across {len(pairs)} load(s).")
                # A remainder is an element written by a load whose row is gone:
                # nothing maps it, and saying so is better than leaving it quiet.
                if left or left_edges:
                    click.echo(f"{left} node(s) and {left_edges} edge(s) carry a stamp no load claims.")
        finally:
            await engine.dispose()

    asyncio.run(work())
