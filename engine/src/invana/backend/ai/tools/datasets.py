"""``datasets.read``: the person's datasets and one dataset's shape, read as the person; never a row's value.

A dataset is anything a connection holds as rows: a table, a view, a file, a web extract. ``find_datasets`` lists the
person's connections that hold datasets, each with its datasets' names, kinds, counts, the model type a dataset was
shaped for (``fit``) and its earlier versions; ``read_dataset`` answers one dataset's fields with their types and, over
its first rows, how many are empty and how many distinct. Every read goes through the connection's own tools
(``list_datasets``, ``read_rows``), guarded for the person::

    result = await call(run, "find_datasets", {})
    result = await call(run, "read_dataset", {"connection": "lake", "dataset": "airports.jsonl"})
    result.text   # {"fields": [{"name": "code", "type": "string", "empty": 0, "distinct": 2}], "sampled": 2, ...}

A load proposal (``load.run``) names a dataset as these tools do.
"""

from collections.abc import Hashable
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.ai.tools.registry import Text, ToolResult, ToolRun, as_json, skill, tool
from invana.backend.connectors.connections import Connection, connector_kind, list_connections
from invana.backend.connectors.manifest import Capability
from invana.backend.connectors.sources.datasets.base import MAX_LIMIT, Dataset, DatasetConnector
from invana.backend.core.errors import InvanaError, NotFound, ValidationFailed

DATASETS_READ = skill("datasets.read", "Read datasets")

DATASETS_SHOWN = 50  # a connection's datasets listed in one answer; the rest are counted


def holds_datasets(connection: Connection) -> bool:
    """Whether ``connection``'s kind reads as datasets."""
    try:
        return Capability.DATASETS in connector_kind(connection.kind).manifest.capabilities
    except InvanaError:  # a kind whose package is gone
        return False


async def dataset_source(session: AsyncSession, run: ToolRun, name: str) -> Connection:
    """The person's connection ``name`` that holds datasets; not found otherwise."""
    found = next((c for c in await list_connections(session, run.principal.user_id) if c.name == name), None)
    if found is None or not holds_datasets(found):
        raise NotFound(f"You have no connection named {name} that holds datasets; find_datasets lists them.")
    return found


def _listed(d: Dataset) -> dict[str, Any]:
    out: dict[str, Any] = {"name": d.name, "kind": d.kind, "count": d.count, "fields": len(d.fields)}
    if d.fit is not None:
        out["fit"] = d.fit.model_dump()
    if d.earlier:
        out["earlier"] = len(d.earlier)
    return out


class FindDatasets(BaseModel):
    connection: Text | None = Field(default=None, description="Only this connection's datasets.")


@tool(
    "find_datasets",
    DATASETS_READ,
    "Your connections that hold datasets (tables, files, web extracts), each with its datasets' names, kinds, row "
    "counts, and the model type a dataset was shaped for (fit).",
)
async def find_datasets(run: ToolRun, args: FindDatasets) -> ToolResult:
    """Every connection of the person's that holds datasets, or the one named, with its datasets."""
    async with run.database.session() as session:
        sources = [c for c in await list_connections(session, run.principal.user_id) if holds_datasets(c)]
    if args.connection is not None:
        sources = [c for c in sources if c.name == args.connection]
    found: list[dict[str, Any]] = []
    total = 0
    for connection in sources:
        try:
            datasets = await (await run.pool.guarded(connection, run.principal, run.record)).datasets()
        except InvanaError as error:
            found.append({"connection": connection.name, "kind": connection.kind, "refused": error.detail})
            continue
        total += len(datasets)
        shown = datasets[:DATASETS_SHOWN]
        found.append(
            {
                "connection": connection.name,
                "kind": connection.kind,
                "datasets": [_listed(d) for d in shown],
                **({"more": len(datasets) - len(shown)} if len(datasets) > len(shown) else {}),
            }
        )
    return ToolResult(as_json({"connections": found}), result=f"{total} datasets")


class ReadDataset(BaseModel):
    connection: Text = Field(description="The connection's name, as find_datasets lists it.")
    dataset: Text = Field(description="The dataset's name, or an earlier version's.")


def _key(value: Any) -> Hashable:
    return value if isinstance(value, Hashable) else as_json(value)


@tool(
    "read_dataset",
    DATASETS_READ,
    "One dataset's shape: its fields with their types and, over its first rows, how many are empty and how many "
    "distinct; its fit and earlier versions. Never a value.",
)
async def read_dataset(run: ToolRun, args: ReadDataset) -> ToolResult:
    """One dataset's fields, typed, with empty and distinct counts over its first rows; no value is answered."""
    async with run.database.session() as session:
        connection = await dataset_source(session, run, args.connection)
    source = await run.pool.guarded(connection, run.principal, run.record)
    if not isinstance(source.connector, DatasetConnector):
        raise ValidationFailed(f"{connection.name} holds no datasets.")
    datasets = await source.datasets()
    listed = next((d for d in datasets if d.name == args.dataset), None)
    if listed is None:  # an earlier version is read by its own name
        earlier = next((d for d in datasets for e in d.earlier if e.name == args.dataset), None)
        if earlier is None:
            raise NotFound(f"{connection.name} holds no dataset {args.dataset}; find_datasets lists them.")
        listed = earlier
    rows = await source.rows(args.dataset, MAX_LIMIT)
    fields = []
    for f in listed.fields:
        values = [row.get(f.name) for row in rows]
        held = [v for v in values if v not in (None, "")]
        fields.append(
            {"name": f.name, "type": f.type, "empty": len(values) - len(held), "distinct": len(set(map(_key, held)))}
        )
    shape = {
        "connection": connection.name,
        "dataset": args.dataset,
        "kind": listed.kind,
        "count": listed.count,
        "sampled": len(rows),
        "fields": fields,
        "fit": listed.fit.model_dump() if listed.fit else None,
        "earlier": [e.model_dump(mode="json") for e in listed.earlier],
    }
    return ToolResult(as_json(shape), result=f"{len(fields)} fields")
