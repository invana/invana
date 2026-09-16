"""The rows a stitch's edges arrive as (load-data.md C7, LD19 · stitch-models.md ST51).

A relationship stitch whose endpoints are their own fact has no key pair to join. Its
edges arrive as records, one row per edge, in the dataset's own
``stitches/<EDGE_TYPE>.json`` — the same shape ``edges/`` uses:

    {"id": "ABOUT_TWEET_0066", "from": "TWEET_0066", "to": "ART_001",
     "properties": {"via": "quote"}}

The edge type is in neither model, because a cross-model edge belongs to the stitch. So
the **stitch is the check**: these rows are written only for a declared, active link that
names this dataset and this edge type. Endpoints resolve by id against the whole graph
and one that resolves nowhere is rejected naming both (LD7), never written as a dangle.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from invana.apps.modeller.solve import stamp

if TYPE_CHECKING:
    from invana.apps.modeller.models import ModelLink
    from invana.graph.connectors.base.connector import BaseConnector

#: Where a dataset keeps the rows of a stitch it supplies (LD19).
FOLDER = "stitches"


@dataclass
class Loaded:
    """One stitch's rows, written. ``rejected`` is an endpoint that resolved nowhere."""

    link_id: str
    edge_type: str
    written: int = 0
    rejected: int = 0
    #: Why nothing was read at all — a missing file is the ordinary case, not a failure.
    skipped: str = ""
    report: list[dict] = field(default_factory=list)


def dataset_root(storage_uri: str) -> Path:
    """The folder behind a dataset's `file://…` — the only scheme there is today."""
    parsed = urlparse(storage_uri)
    return Path(parsed.path if parsed.scheme == "file" else storage_uri)


def rows_path(root: Path, edge_type: str) -> Path | None:
    """`<root>/stitches/<EDGE_TYPE>.json`, or the same file loose in the folder."""
    for candidate in (root / FOLDER / f"{edge_type}.json", root / f"{edge_type}.json"):
        if candidate.is_file():
            return candidate
    return None


def _label(name: str) -> str:
    if "`" in name:
        raise ValueError(f"Invalid edge type: {name!r}")
    return f"`{name}`"


def write_query(edge_type: str) -> str:
    """MERGE one row's edge between two nodes already in the graph."""
    return (
        "MATCH (a {id: $from_id}), (b {id: $to_id}) "
        f"MERGE (a)-[r:{_label(edge_type)}]->(b) SET r += $props, r += $prov "
        "RETURN 1 AS ok"
    )


def _provenance(link: ModelLink, *, model_id: str | None, record_id: str, file: str) -> dict[str, Any]:
    """Both marks at once (ST52): a record somebody loaded, and a stitch's edge.

    The loaded half names the **model** the rows conform to, like every other
    written element (BD17) — an edge shipped as data is a record, and a record
    belongs to a model.
    """
    return {
        **stamp(link),
        "_inv_model_id": model_id or "",
        "_inv_record_id": record_id,
        "_inv_file": file,
    }


async def load_stitch_rows(
    connector: BaseConnector,
    link: ModelLink,
    *,
    root: Path,
    model_id: str | None = None,
) -> Loaded:
    """Write the rows *root* ships for *link*. The connector is already open.

    A missing file is reported, not raised: a dataset may simply not carry the rows
    yet, and the import that does carry them writes them then.
    """
    result = Loaded(link_id=link.id, edge_type=link.edge_type or "")
    if not link.edge_type or not link.dataset_id:
        result.skipped = "not a dataset-sourced stitch"
        return result

    path = rows_path(Path(root), link.edge_type)
    if path is None:
        result.skipped = f"no {FOLDER}/{link.edge_type}.json in this dataset"
        return result

    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result.skipped = f"{path.name} could not be read: {exc}"
        return result

    file = f"{FOLDER}/{path.name}"
    query = write_query(link.edge_type)
    for index, record in enumerate(records):
        source, target = record.get("from"), record.get("to")
        params = {
            "from_id": source,
            "to_id": target,
            "props": dict(record.get("properties") or {}),
            "prov": _provenance(link, model_id=model_id, record_id=str(record.get("id", "")), file=file),
        }
        response = await connector.execute(query, params)
        rows = getattr(response, "records", None) or getattr(response, "rows", None) or []
        if rows:
            result.written += 1
        else:
            result.rejected += 1
            result.report.append(
                {
                    "file": file,
                    "record_index": index,
                    "record_id": record.get("id"),
                    "field": None,
                    "rule": "unresolved_endpoint",
                    "message": (f"{link.edge_type}: neither this dataset nor the graph holds {source!r} → {target!r}."),
                }
            )
    return result
