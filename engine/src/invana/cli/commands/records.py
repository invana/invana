"""``invana records``: a model's records, one record with who wrote each value, and its history.

Read inside a World, as the signed-in user, with the Graph's guardrails applied::

    invana records list air --model Air --type Airport --where runways=2 --q BE
    invana records show air --model Air --type Airport BER
    invana records history air --model Air --type Airport BER
"""

from typing import Annotated

import typer

from invana.backend.core.errors import ValidationFailed
from invana.backend.graphdata.records import Record, RecordEvent, RecordPage, get_record, list_records, record_history
from invana.backend.graphdata.run import Acting
from invana.backend.graphs.graphs import get_graph
from invana.cli.signed_in import JsonOption, TokenOption, printed, signed_in, table

records = typer.Typer(help="Read a model's records.", no_args_is_help=True)

ModelOption = Annotated[str, typer.Option(help="The model.")]
TypeOption = Annotated[str, typer.Option("--type", help="The node type.")]
WorldOption = Annotated[str | None, typer.Option(help="Read inside this World; the default World when not given.")]


def _where(pairs: list[str] | None) -> dict[str, str]:
    found = {}
    for pair in pairs or []:
        name, sep, value = pair.partition("=")
        if not sep or not name:
            raise ValidationFailed(f"{pair!r} is not PROPERTY=VALUE.")
        found[name] = value
    return found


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
        g = await get_graph(acting.session, graph)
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
        g = await get_graph(acting.session, graph)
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
        g = await get_graph(acting.session, graph)
        return await record_history(acting, g, model=model, type=type_, key=key)

    events = signed_in(token, work, "invana records history")
    if printed(events, as_json):
        return
    for e in events:
        typer.echo(f"{e.load.at:%Y-%m-%d %H:%M}  {e.kind}  by {e.load.by}  ({e.load.how}: {e.load.source})")
        for c in e.changes:
            typer.echo(f"    {c.property}: {c.before} → {c.after}")
