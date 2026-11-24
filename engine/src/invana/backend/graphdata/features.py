"""The features Graph Data runs, and the tools each calls (docs: architecture/graph-data.md#tools).

A load reads rows (a file in storage, or a dataset of a connection) and reads
and writes the graph; a fix or an add writes rows typed by hand, so it reads no
source; a merge reads, writes and deletes records; an undo reads the graph and
deletes, restores or makes again what a load wrote. What it writes is known only once its rows are checked,
so the record write tools are ``per_run``: the preview and the run ask for the
ones they found, before anything is written::

    @feature(LOAD_DATA)
    async def _write(..., graph: Guarded, rows: Guarded):
        graph.require(CREATE_RECORDS)      # refused here, by name, when the role lacks it
"""

from invana.backend.connectors.sources.datasets.tools import READ_ROWS
from invana.backend.connectors.sources.graph.tools import (
    CREATE_RECORDS,
    DELETE_RECORDS,
    READ_RECORDS,
    UPDATE_RECORDS,
)
from invana.backend.connectors.tools import Feature

LOAD_DATA = Feature(
    "load_data", "Load data into a model", (READ_RECORDS, READ_ROWS), per_run=(CREATE_RECORDS, UPDATE_RECORDS)
)
HAND_DATA = Feature(
    "hand_data", "Fix values and add records by hand", (READ_RECORDS,), per_run=(CREATE_RECORDS, UPDATE_RECORDS)
)
MERGE_RECORDS = Feature(
    "merge_records",
    "Merge records into one",
    (READ_RECORDS,),
    per_run=(CREATE_RECORDS, UPDATE_RECORDS, DELETE_RECORDS),
)
UNDO_LOAD = Feature(
    "undo_load", "Undo a load", (READ_RECORDS,), per_run=(CREATE_RECORDS, DELETE_RECORDS, UPDATE_RECORDS)
)
RECORDS = Feature("records", "Read a model's records", (READ_RECORDS,))
