"""A dataset source's tools: what each covers on ``DatasetConnector``, and who may call it by default.

Labelled once on the contract (``base.py``); every protocol base and vendor inherits them.
``read_rows`` names its dataset, so every call is recorded with the dataset it read.
"""

from invana.backend.access.roles import EVERYONE
from invana.backend.connectors.manifest import Capability
from invana.backend.connectors.tools import Kind, Tool

LIST_DATASETS = Tool(
    "list_datasets",
    "List datasets",
    "What the source holds, by name: each dataset's kind, count and fields.",
    Kind.READ,
    EVERYONE,
    needs=Capability.DATASETS,
)
READ_ROWS = Tool(
    "read_rows",
    "Read rows",
    "The first rows of one dataset, as plain values.",
    Kind.READ,
    EVERYONE,
    needs=Capability.ROWS,
    dataset_arg="dataset",
)
