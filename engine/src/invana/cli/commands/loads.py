"""``invana loads``: load files and datasets into a model, look at what a load did, and undo it.

Every command runs in process as the signed-in user, so a load runs inside the
command: ``run`` and ``undo`` wait until it settles, showing progress, and
Ctrl-C ends it ``failed``, with what it wrote logged and undoable::

    invana loads create air airports.csv --model Air --type Airport --run --yes
    invana loads create air ./data --model Air --run       # Airport.csv, Country.csv, In.csv: nodes first
    invana loads create air routes:public.airport_in --model Air --type In --from from --to to
    invana loads undo air 0192… --yes
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy import select

from invana.backend.core.errors import ValidationFailed
from invana.backend.graphdata.check import Mapping
from invana.backend.graphdata.loads import FileFormat, Load, LoadState, RecordKind, get_load, list_loads, load_filters
from invana.backend.graphdata.log import load_changes, load_refusals, refusals_csv
from invana.backend.graphdata.run import (
    Acting,
    LoadPreview,
    LoadView,
    create_load,
    discard_load,
    load_views,
    map_load,
    preview_load,
    run_load,
    wait_load,
)
from invana.backend.graphdata.undo import preview_undo, undo_load
from invana.backend.graphs.graphs import Graph, get_graph
from invana.backend.ontology.models.store import active_version, get_model, version_view
from invana.cli.signed_in import JsonOption, TokenOption, printed, signed_in, table

loads = typer.Typer(help="Load files and datasets into a model, and undo them.", no_args_is_help=True)

CHUNK = 1_048_576
FORMATS = {f".{f.value}" for f in FileFormat}

MapOption = Annotated[list[str] | None, typer.Option("--map", help="COLUMN=PROPERTY; repeat it.")]
FromOption = Annotated[str | None, typer.Option("--from", help="An edge type's source key column.")]
ToOption = Annotated[str | None, typer.Option("--to", help="An edge type's target key column.")]
PointOption = Annotated[list[str] | None, typer.Option("--point", help="PROPERTY=LAT,LON; repeat it.")]
YesOption = Annotated[bool, typer.Option("--yes", help="Write without asking.")]


def _pair(text: str, what: str) -> tuple[str, str]:
    left, sep, right = text.partition("=")
    if not sep or not left or not right:
        raise ValidationFailed(f"{text!r} is not {what}.")
    return left, right


def _mapped(
    base: Mapping,
    maps: list[str] | None,
    unmaps: list[str] | None,
    from_: str | None,
    to: str | None,
    points: list[str] | None,
) -> Mapping:
    """``base`` with the command line's changes."""
    mapping = base.model_copy(deep=True)
    for text in maps or []:
        column, prop = _pair(text, "COLUMN=PROPERTY")
        mapping.columns[column] = prop
    for column in unmaps or []:
        mapping.columns[column] = None
    for text in points or []:
        prop, columns = _pair(text, "PROPERTY=LAT,LON")
        lat, sep, lon = columns.partition(",")
        if not sep:
            raise ValidationFailed(f"{text!r} is not PROPERTY=LAT,LON.")
        mapping.points[prop] = [lat.strip(), lon.strip()]
    mapping.source = from_ or mapping.source
    mapping.target = to or mapping.target
    return mapping


def _changed(*options: object) -> bool:
    return any(o for o in options)


async def _chunks(path: Path) -> AsyncIterator[bytes]:
    with path.open("rb") as stream:
        while chunk := await asyncio.to_thread(stream.read, CHUNK):
            yield chunk


async def _found(acting: Acting, graph: str, load_id: str) -> tuple[Graph, Load]:
    g = await get_graph(acting.session, graph, acting.principal.user_id)
    try:
        key = uuid.UUID(load_id)
    except ValueError as error:
        raise ValidationFailed(f"{load_id!r} is not a load id.") from error
    return g, await get_load(acting.session, g, key)


async def _view(acting: Acting, load: Load) -> LoadView:
    return (await load_views(acting.session, [load]))[0]


def _show(view: LoadView) -> None:
    typer.echo(f"{view.id}  {view.state}  into {view.model}.{view.type} v{view.version}  from {view.source}")
    if view.how.value == "undo":
        typer.echo(f"  removed {view.removed}, made again {view.created}, restored {view.restored}, kept {view.kept}")
    elif view.how.value == "merge" and view.state is not LoadState.DRAFT:
        typer.echo(
            f"  merged {view.merged}, values changed {view.values_changed}, "
            f"edges moved {view.edges_moved}, dropped {view.edges_dropped}"
        )
    elif view.state is not LoadState.DRAFT:
        typer.echo(
            f"  created {view.created}, updated {view.updated}, unchanged {view.unchanged}, "
            f"values changed {view.values_changed}, refused {view.refused}"
        )
    if view.error:
        typer.echo(f"  error: {view.error}")


def _show_mapping(view: LoadView) -> None:
    rows = [[column, prop or "—"] for column, prop in view.mapping.columns.items()]
    rows += [[f"{lat}, {lon}", prop] for prop, (lat, lon) in view.mapping.points.items()]
    if view.mapping.source or view.mapping.target:
        rows += [[view.mapping.source or "—", "(from)"], [view.mapping.target or "—", "(to)"]]
    table(rows, ["column", "property"])


def _show_preview(preview: LoadPreview) -> None:
    typer.echo(
        f"{preview.rows} rows: {preview.created} to create, {preview.updated} to update "
        f"({preview.values_changed} values), {preview.unchanged} unchanged, {preview.refused} refused"
    )
    for r in preview.refusals[:10]:
        typer.echo(f"  row {r.row}: {r.code} — {r.message}")


async def _wait(acting: Acting, load: Load) -> Load:
    """Wait for a running load, showing its progress on one line."""
    waiter = asyncio.ensure_future(wait_load(acting, load))
    while not waiter.done():
        await asyncio.wait({waiter}, timeout=0.5)
        if not waiter.done():
            async with acting.pool.database.session() as session:
                done = await session.scalar(select(Load.progress).where(Load.id == load.id))
            typer.echo(f"\r  {done or 0:,} rows", nl=False)
    typer.echo("\r", nl=False)
    return waiter.result()


async def _ask(question: str) -> bool:
    return await asyncio.to_thread(typer.confirm, question)


async def _run(acting: Acting, load: Load, yes: bool) -> Load:
    """Preview, ask unless ``yes``, then run and wait."""
    preview = await preview_load(acting, load)
    _show_preview(preview)
    if not yes and not await _ask("Write it?"):
        await discard_load(acting, load)
        await acting.session.commit()
        typer.echo("Nothing written; the draft is discarded.")
        return load
    await run_load(acting, load)
    return await _wait(acting, load)


async def _folder(acting: Acting, graph: Graph, folder: Path, model: str) -> list[tuple[str, Path]]:
    """The folder's files named for a type of ``model``, node types first."""
    found = await get_model(acting.session, graph, model)
    active = await active_version(acting.session, found)
    if active is None:
        raise ValidationFailed(f"{model} has no active version.")
    content = await version_view(acting.session, active)
    order = [t.name for t in content.node_types] + [t.name for t in content.edge_types]
    files = {p.stem: p for p in sorted(folder.iterdir()) if p.suffix.lower() in FORMATS}
    for stem in sorted(set(files) - set(order)):
        typer.echo(f"skipped {files[stem].name}: {model} has no type {stem}", err=True)
    return [(name, files[name]) for name in order if name in files]


@loads.command("create")
def create(
    graph: str,
    source: Annotated[str, typer.Argument(help="A file, a folder of <Type>.csv files, or CONNECTION:DATASET.")],
    model: Annotated[str, typer.Option(help="The model to load into.")],
    type_: Annotated[str | None, typer.Option("--type", help="The type; a folder names it by file.")] = None,
    map_: MapOption = None,
    from_: FromOption = None,
    to: ToOption = None,
    point: PointOption = None,
    run: Annotated[bool, typer.Option("--run", help="Preview, ask, then write.")] = False,
    yes: YesOption = False,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """Make a draft load of a file, a folder or a dataset; with --run, write it too."""
    path = Path(source)

    async def work(acting: Acting) -> list[LoadView]:
        g = await get_graph(acting.session, graph, acting.principal.user_id)
        if path.is_dir():
            sources = [(name, {"file": (p.name, _chunks(p))}) for name, p in await _folder(acting, g, path, model)]
        else:
            if type_ is None:
                raise ValidationFailed("Name the type with --type.")
            if path.is_file():
                sources = [(type_, {"file": (path.name, _chunks(path))})]
            elif ":" in source:
                connection, _, dataset = source.partition(":")
                sources = [(type_, {"source": (connection, dataset)})]
            else:
                raise ValidationFailed(f"{source} is no file or folder, nor CONNECTION:DATASET.")
        done = []
        for name, given in sources:
            load = await create_load(acting, g, model=model, type=name, **given)
            if _changed(map_, from_, to, point) and not path.is_dir():
                mapping = _mapped(Mapping.model_validate(load.mapping), map_, None, from_, to, point)
                await map_load(acting, load, mapping)
            await acting.session.commit()
            view = await _view(acting, load)
            if not as_json:
                _show(view)
                _show_mapping(view)
            if run:
                load = await _run(acting, load, yes)
                view = await _view(acting, load)
                if not as_json:
                    _show(view)
            done.append(view)
        return done

    printed(signed_in(token, work, "invana loads create"), as_json)


@loads.command("map")
def map_(
    graph: str,
    load: str,
    map_: MapOption = None,
    unmap: Annotated[list[str] | None, typer.Option("--unmap", help="A column not to load; repeat it.")] = None,
    from_: FromOption = None,
    to: ToOption = None,
    point: PointOption = None,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """Change a draft's mapping."""

    async def work(acting: Acting) -> LoadView:
        _, found = await _found(acting, graph, load)
        mapping = _mapped(Mapping.model_validate(found.mapping), map_, unmap, from_, to, point)
        await map_load(acting, found, mapping)
        return await _view(acting, found)

    view = signed_in(token, work, "invana loads map")
    if not printed(view, as_json):
        _show_mapping(view)


@loads.command("preview")
def preview(graph: str, load: str, token: TokenOption = None, as_json: JsonOption = False) -> None:
    """What a draft would write; nothing is written."""

    async def work(acting: Acting) -> LoadPreview:
        _, found = await _found(acting, graph, load)
        return await preview_load(acting, found)

    found = signed_in(token, work, "invana loads preview")
    if not printed(found, as_json):
        _show_preview(found)


@loads.command("run")
def run_(graph: str, load: str, token: TokenOption = None, as_json: JsonOption = False) -> None:
    """Write a draft, showing progress, and print what it did."""

    async def work(acting: Acting) -> LoadView:
        _, found = await _found(acting, graph, load)
        await run_load(acting, found)
        return await _view(acting, await _wait(acting, found))

    view = signed_in(token, work, "invana loads run")
    if not printed(view, as_json):
        _show(view)


@loads.command("list")
def list_(
    graph: str,
    model: Annotated[str | None, typer.Option()] = None,
    type_: Annotated[str | None, typer.Option("--type")] = None,
    state: Annotated[LoadState | None, typer.Option()] = None,
    by: Annotated[str | None, typer.Option(help="A username.")] = None,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """Loads, newest first."""

    async def work(acting: Acting) -> list[LoadView]:
        g = await get_graph(acting.session, graph, acting.principal.user_id)
        filters = await load_filters(acting.session, g, model=model, type=type_, by=by)
        if filters is None:
            return []
        return await load_views(
            acting.session, await list_loads(acting.session, g, **filters, state=state, limit=limit)
        )

    views = signed_in(token, work, "invana loads list")
    if not printed(views, as_json):
        table(
            [
                [v.id, v.state, f"{v.model}.{v.type}", v.how, v.source, v.by, f"{v.created_at:%Y-%m-%d %H:%M}"]
                for v in views
            ],
            ["id", "state", "into", "how", "source", "by", "made"],
        )


@loads.command("show")
def show(graph: str, load: str, token: TokenOption = None, as_json: JsonOption = False) -> None:
    """A load's counts, state and steps."""

    async def work(acting: Acting) -> LoadView:
        _, found = await _found(acting, graph, load)
        return await _view(acting, found)

    view = signed_in(token, work, "invana loads show")
    if not printed(view, as_json):
        _show(view)
        for step in view.steps:
            typer.echo(f"  {step['at'][:19]}  {step['step']}: {step['detail']}")


@loads.command("changes")
def changes(
    graph: str,
    load: str,
    property_: Annotated[str | None, typer.Option("--property")] = None,
    kind: Annotated[RecordKind | None, typer.Option()] = None,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """The values a load wrote, each with the value before it."""

    async def work(acting: Acting) -> list:
        g, found = await _found(acting, graph, load)
        return await load_changes(acting.session, g, found, kind=kind, property=property_, limit=limit)

    rows = signed_in(token, work, "invana loads changes")
    if not printed(rows, as_json):
        table(
            [[c.record_key, c.kind, c.property, c.before, c.after] for c in rows],
            ["record", "kind", "property", "before", "after"],
        )


@loads.command("refusals")
def refusals(
    graph: str,
    load: str,
    csv_file: Annotated[Path | None, typer.Option("--csv", help="Write the refused rows to this CSV file.")] = None,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """Why rows were kept out; with --csv, the refused rows to fix and load again."""

    async def work(acting: Acting) -> list:
        g, found = await _found(acting, graph, load)
        if csv_file is not None:
            with csv_file.open("w", encoding="utf-8", newline="") as out:
                async for line in refusals_csv(acting.session, g, found):
                    out.write(line)
            return []
        return await load_refusals(acting.session, g, found, limit=limit)

    rows = signed_in(token, work, "invana loads refusals")
    if csv_file is not None:
        typer.echo(f"Refused rows written to {csv_file}.")
    elif not printed(rows, as_json):
        table([[r.row, r.code, r.message] for r in rows], ["row", "code", "reason"])


@loads.command("undo")
def undo(graph: str, load: str, yes: YesOption = False, token: TokenOption = None, as_json: JsonOption = False) -> None:
    """Show what undoing a load would do, ask, then undo it."""

    async def work(acting: Acting) -> LoadView | None:
        _, found = await _found(acting, graph, load)
        would = await preview_undo(acting, found)
        typer.echo(
            f"Undo removes {would.removed} records ({would.edges_removed} edges with them), "
            f"restores {would.restored} values, keeps {would.kept} changed since."
        )
        if not yes and not await _ask("Undo it?"):
            return None
        undoing = await undo_load(acting, found)
        return await _view(acting, await _wait(acting, undoing))

    view = signed_in(token, work, "invana loads undo")
    if view is not None and not printed(view, as_json):
        _show(view)


@loads.command("discard")
def discard(graph: str, load: str, token: TokenOption = None) -> None:
    """Drop a draft and its upload."""

    async def work(acting: Acting) -> None:
        _, found = await _found(acting, graph, load)
        await discard_load(acting, found)

    signed_in(token, work, "invana loads discard")
    typer.echo(f"Discarded {load}.")
