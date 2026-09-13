"""`invana datasets ...` — dataset ingestion (docs/for-developers/modules/bring-data-in/features/load-data.md)."""

from __future__ import annotations

import asyncio

import click
from sqlalchemy import or_, select

from invana.auth.models import User
from invana.cli.principal import invocation, shell_label
from invana.datasets.importer import DatasetImportError, import_dataset
from invana.db import create_db_engine, create_session_factory
from invana.graphs.models import Graph

# A run trace opens a `Thought`, whose `message_id` points at `session_messages`
# (thinking/models.py). The server imports every model at startup, so the mapper can
# resolve that foreign key; a CLI process imports only what it names, so without this
# the first flush raises NoReferencedTableError and no dataset can be imported at all.
from invana.sessions.models import SessionMessage  # noqa: F401


@click.group("datasets")
def datasets_cmd() -> None:
    """Dataset ingestion."""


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
            graph = (
                await session.execute(
                    select(Graph)
                    .join(User, User.id == Graph.created_by_id)
                    .where(User.username == username, Graph.slug == slug)
                )
            ).scalar_one_or_none()
            if graph is None:
                raise click.UsageError(f"Graph {graph_ref!r} not found.")

            actor_id: str | None = None
            actor_label = shell_label()
            if user_ref:
                actor = (
                    await session.execute(select(User).where(or_(User.username == user_ref, User.email == user_ref)))
                ).scalar_one_or_none()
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
                )
            except DatasetImportError as exc:
                raise click.ClickException(str(exc)) from exc

            status = job.status
            processed, total, errors = job.records_processed, job.records_total, job.error_count
            report = job.report or {}
            thinking_id = job.thinking_id

        click.echo(f"Import {status}: {processed}/{total} records written, {errors} reported.")
        if thinking_id:
            click.echo(f"  run {thinking_id}")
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
