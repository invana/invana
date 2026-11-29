"""Fix values and Add by hand: loads whose rows are typed, not read from a file or a dataset.

A fix updates records that exist; an add creates new ones. Each makes a draft that
is previewed, run and undone like any load (``run.py``, ``undo.py``)::

    load = await fix_records(
        acting, graph, model="Air", type="Airport",
        rows=[HandRow(key="BER", values={"opened": "2020-10-31"}, seen={"opened": None})],
        note="From the airport's opening notice",
    )
    preview = await preview_load(acting, load)   # stale and missing rows refused, nothing written
    load = await run_load(acting, load)

A row carries only the properties touched: an absent one keeps its value, ``null``
clears it on a fix. ``seen`` holds the values shown when the row was typed; one
stored since that differs refuses the row (``value.changed_since``).
"""

from invana.backend.connectors.connections import get_connection
from invana.backend.core.errors import ValidationFailed
from invana.backend.graphdata.check import HandRow, check_mapping, typed_rows
from invana.backend.graphdata.errors import HandNodeOnly, MappingInvalid, NoActiveVersion, TooLarge
from invana.backend.graphdata.loads import How, Load, TypeKind
from invana.backend.graphdata.run import Acting, add_step, deprecation_warnings, into, protocol_of, type_named
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.store import active_version, get_model, version_view


async def fix_records(
    acting: Acting, graph: Graph, *, model: str, type: str, rows: list[HandRow], note: str | None = None
) -> Load:
    """A draft that writes the values typed into records of ``type`` that exist; ``how`` ``fix``."""
    return await _typed(acting, graph, How.FIX, model, type, rows, note)


async def add_records(
    acting: Acting, graph: Graph, *, model: str, type: str, rows: list[HandRow], note: str | None = None
) -> Load:
    """A draft that creates the records typed in ``type``; ``how`` ``add``."""
    return await _typed(acting, graph, How.ADD, model, type, rows, note)


async def _typed(
    acting: Acting, graph: Graph, how: How, model: str, type_: str, rows: list[HandRow], note: str | None
) -> Load:
    if not rows:
        raise ValidationFailed("Type at least one record.")
    if len(rows) > acting.settings.load_batch:
        raise TooLarge(f"At most {acting.settings.load_batch:,} records are typed at once; load a file instead.")
    session = acting.session
    found = await get_model(session, graph, model)
    active = await active_version(session, found)
    if active is None:
        raise NoActiveVersion(f"{found.name} has no active version.")
    content = await version_view(session, active)
    type_key = type_named(content, type_)
    target = into(content, type_key).target
    if target.kind is TypeKind.EDGE:
        raise HandNodeOnly(f"{type_} is an edge type; values are typed into node types only.")
    unknown = sorted({n for row in rows for n in [*row.values, *row.seen] if target.property(n) is None})
    if unknown:
        raise MappingInvalid(f"{target.name} declares no property {', '.join(unknown)}.")
    mapping, _ = typed_rows(target, rows)
    connection = await get_connection(session, graph.connection_id, graph.owner_id)
    check_mapping(target, mapping, list(mapping.columns), protocol_of(connection))
    records = f"{len(rows)} record{'s' if len(rows) != 1 else ''}"
    load = Load(
        graph_id=graph.id,
        model_id=found.id,
        version_id=active.id,
        type_key=type_key,
        type_kind=target.kind,
        how=how,
        source=f"{'Fixed' if how is How.FIX else 'Added'} by hand · {records}",
        columns=list(mapping.columns),
        mapping=mapping.model_dump(mode="json"),
        warnings=deprecation_warnings(content, type_key, mapping),
        input={"rows": [row.model_dump(mode="json") for row in rows]},
        note=note.strip() or None if note else None,
        rows=len(rows),
        created_by=acting.principal.user_id,
        steps=[],
    )
    add_step(load, "received", f"{records} typed")
    session.add(load)
    await session.flush()
    return load
