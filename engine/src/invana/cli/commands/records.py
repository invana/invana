"""``invana records``: a model's records, one record with who wrote each value, its history; fix and add by hand.

Read inside a World, as the signed-in user, with the Graph's guardrails applied::

    invana records list air --model Air --type Airport --where runways=2 --q BE
    invana records show air --model Air --type Airport BER
    invana records history air --model Air --type Airport BER

A fix and an add are loads typed on the command line: previewed, asked, written,
and undone with ``invana loads undo``::

    invana records fix air --model Air --type Airport BER TXL --set runways=2 --clear opened --note "From the AIP"
    invana records add air --model Air --type Airport --set code=EIN --set name=Eindhoven
    invana records merge air --model Air --type Airport BER SXF --keep elevation=SXF
"""

from typing import Annotated

import typer

from invana.backend.core.errors import ValidationFailed
from invana.backend.graphdata.check import HandRow
from invana.backend.graphdata.errors import NoActiveVersion, RecordNotFound, UnknownType
from invana.backend.graphdata.hand import add_records, fix_records
from invana.backend.graphdata.merge import MergePreview, merge_records, preview_merge, run_merge
from invana.backend.graphdata.records import Record, RecordEvent, RecordPage, get_record, list_records, record_history
from invana.backend.graphdata.run import Acting, LoadView, discard_load
from invana.backend.graphs.graphs import Graph, get_graph
from invana.backend.ontology.models.store import active_version, get_model, version_view
from invana.backend.ontology.scope.scope import MASK
from invana.cli.commands.loads import YesOption, _ask, _run, _show, _view, _wait
from invana.cli.signed_in import JsonOption, TokenOption, printed, signed_in, table

records = typer.Typer(help="Read a model's records; fix and add them by hand.", no_args_is_help=True)

ModelOption = Annotated[str, typer.Option(help="The model.")]
TypeOption = Annotated[str, typer.Option("--type", help="The node type.")]
WorldOption = Annotated[str | None, typer.Option(help="Read inside this World; the default World when not given.")]
SetOption = Annotated[list[str] | None, typer.Option("--set", help="PROPERTY=VALUE; repeat it.")]
NoteOption = Annotated[str | None, typer.Option(help="Why, kept with the load.")]


def _where(pairs: list[str] | None) -> dict[str, str]:
    found = {}
    for pair in pairs or []:
        name, sep, value = pair.partition("=")
        if not sep or not name:
            raise ValidationFailed(f"{pair!r} is not PROPERTY=VALUE.")
        found[name] = value
    return found


async def _key_of(acting: Acting, graph: Graph, model: str, type_: str) -> str:
    """The key property of ``type_`` in ``model``'s active version."""
    found = await get_model(acting.session, graph, model)
    active = await active_version(acting.session, found)
    if active is None:
        raise NoActiveVersion(f"{found.name} has no active version.")
    node = (await version_view(acting.session, active)).node_type_named(type_)
    if node is None:
        raise UnknownType(f"{found.name} has no node type named {type_!r}.")
    return next(p.name for p in node.properties if p.key)


@records.command("list")
def list_(
    graph: str,
    model: ModelOption,
    type_: TypeOption,
    where: Annotated[list[str] | None, typer.Option(help="PROPERTY=VALUE; repeat it, all must hold.")] = None,
    q: Annotated[str | None, typer.Option(help="Text the key or the first string property contains.")] = None,
    after: Annotated[str | None, typer.Option(help="The key to read after.")] = None,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    world: WorldOption = None,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """A type's records in key order, with the total."""

    async def work(acting: Acting) -> RecordPage:
        g = await get_graph(acting.session, graph, acting.principal.user_id)
        return await list_records(
            acting, g, model=model, type=type_, world=world, where=_where(where), q=q, after=after, limit=limit
        )

    page = signed_in(token, work, "invana records list")
    if printed(page, as_json):
        return
    names = list(dict.fromkeys(k for r in page.records for k in r.values))
    table(
        [[r.values.get(n) for n in names] + [r.source.source if r.source else ""] for r in page.records],
        [*names, "source"],
    )
    more = f"; next: --after {page.next}" if page.next is not None else ""
    typer.echo(f"{len(page.records)} of {page.total}{more}")


@records.command("show")
def show(
    graph: str,
    key: str,
    model: ModelOption,
    type_: TypeOption,
    world: WorldOption = None,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """One record: its values with who wrote each, its provenance, and its edges."""

    async def work(acting: Acting) -> Record:
        g = await get_graph(acting.session, graph, acting.principal.user_id)
        return await get_record(acting, g, model=model, type=type_, key=key, world=world)

    found = signed_in(token, work, "invana records show")
    if printed(found, as_json):
        return
    table(
        [
            [v.property, v.range, v.value, f"{v.written_by.source} by {v.written_by.by}" if v.written_by else ""]
            for v in found.values
        ],
        ["property", "range", "value", "written by"],
    )
    if found.provenance:
        typer.echo(f"last written by load {found.provenance.load_id}, row {found.provenance.row}")
    for e in found.edges:
        typer.echo(f"  {e.count} {e.type} {e.direction} · {e.other}")


@records.command("history")
def history(
    graph: str,
    key: str,
    model: ModelOption,
    type_: TypeOption,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """Every load's write to a record, newest first."""

    async def work(acting: Acting) -> list[RecordEvent]:
        g = await get_graph(acting.session, graph, acting.principal.user_id)
        return await record_history(acting, g, model=model, type=type_, key=key)

    events = signed_in(token, work, "invana records history")
    if printed(events, as_json):
        return
    for e in events:
        typer.echo(f"{e.load.at:%Y-%m-%d %H:%M}  {e.kind}  by {e.load.by}  ({e.load.how}: {e.load.source})")
        for c in e.changes:
            typer.echo(f"    {c.property}: {c.before} → {c.after}")


@records.command("fix")
def fix(
    graph: str,
    keys: Annotated[list[str], typer.Argument(help="The records' keys; each gets the same values.")],
    model: ModelOption,
    type_: TypeOption,
    set_: SetOption = None,
    clear: Annotated[list[str] | None, typer.Option(help="A property to clear; repeat it.")] = None,
    note: NoteOption = None,
    yes: YesOption = False,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """Fix values of records that exist: preview, ask, write; a value changed meanwhile is refused."""
    values: dict[str, str | None] = {**_where(set_), **dict.fromkeys(clear or [])}
    if not values:
        raise typer.BadParameter("Give a value to set (--set) or to clear (--clear).")

    async def work(acting: Acting) -> LoadView:
        g = await get_graph(acting.session, graph, acting.principal.user_id)
        rows = []
        for key in keys:
            try:
                found = await get_record(acting, g, model=model, type=type_, key=key)
                shown = {v.property: v.value for v in found.values}
            except RecordNotFound:
                shown = {}  # refused at the preview: no record has the key
            seen = {name: shown[name] for name in values if name in shown and shown[name] != MASK}
            rows.append(HandRow(key=key, values=values, seen=seen))
        load = await fix_records(acting, g, model=model, type=type_, rows=rows, note=note)
        await acting.session.commit()
        return await _view(acting, await _run(acting, load, yes))

    view = signed_in(token, work, "invana records fix")
    if not printed(view, as_json):
        _show(view)


@records.command("add")
def add(
    graph: str,
    model: ModelOption,
    type_: TypeOption,
    set_: SetOption = None,
    note: NoteOption = None,
    yes: YesOption = False,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """Add one record, its key among the values: preview, ask, write. More is a file: ``invana loads create``."""
    values = _where(set_)

    async def work(acting: Acting) -> LoadView:
        g = await get_graph(acting.session, graph, acting.principal.user_id)
        key = await _key_of(acting, g, model, type_)
        if key not in values:
            raise ValidationFailed(f"Give the key: --set {key}=VALUE.")
        row = HandRow(key=values[key], values={n: v for n, v in values.items() if n != key})
        load = await add_records(acting, g, model=model, type=type_, rows=[row], note=note)
        await acting.session.commit()
        return await _view(acting, await _run(acting, load, yes))

    view = signed_in(token, work, "invana records add")
    if not printed(view, as_json):
        _show(view)


def _show_merge(preview: MergePreview) -> None:
    table(
        [[v.property, v.value, v.taken_from, "changes" if v.changed else ""] for v in preview.values],
        ["property", "value after", "from", ""],
    )
    typer.echo(
        f"{preview.merged} merged into {preview.into}: {preview.values_changed} values changed, "
        f"{preview.edges_moved} edges moved, {preview.edges_dropped} dropped"
    )
    for c in preview.other_edges:
        typer.echo(f"  refused: {c.count} {c.type} {c.direction} ({c.other}), a type the model does not declare")


@records.command("merge")
def merge(
    graph: str,
    into: Annotated[str, typer.Argument(help="The key of the record that survives.")],
    from_: Annotated[list[str], typer.Argument(help="The keys of the records merged into it.")],
    model: ModelOption,
    type_: TypeOption,
    keep: Annotated[list[str] | None, typer.Option(help="PROPERTY=KEY: whose value the survivor keeps.")] = None,
    note: NoteOption = None,
    yes: YesOption = False,
    token: TokenOption = None,
    as_json: JsonOption = False,
) -> None:
    """Merge records into one: print the survivor's values and the edges moved, ask, merge."""

    async def work(acting: Acting) -> LoadView:
        g = await get_graph(acting.session, graph, acting.principal.user_id)
        load = await merge_records(
            acting, g, model=model, type=type_, into=into, from_=from_, keep=_where(keep), note=note
        )
        await acting.session.commit()
        preview = await preview_merge(acting, load)
        await acting.session.commit()
        if not as_json:
            _show_merge(preview)
        if preview.other_edges or (not yes and not await _ask("Merge them?")):
            view = await _view(acting, load)
            await discard_load(acting, load)
            await acting.session.commit()
            typer.echo("Nothing merged; the draft is discarded.")
            return view
        await run_merge(acting, load)
        return await _view(acting, await _wait(acting, load))

    view = signed_in(token, work, "invana records merge")
    if not printed(view, as_json):
        _show(view)
