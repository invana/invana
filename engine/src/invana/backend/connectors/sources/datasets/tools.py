"""A dataset source's tools: what each covers on ``DatasetConnector``, and whether it starts on.

Labelled once on the contract (``base.py``, and ``files.py`` for a store's files); every protocol base and vendor
inherits them. ``read_rows`` names its dataset, so every call is recorded with the dataset it read. It is the one
door to a source's data, as rows or as a file whole; the file tools exist only on a store that has files.
"""

from invana.backend.connectors.manifest import Capability
from invana.backend.connectors.tools import Kind, Tool

LIST_DATASETS = Tool(
    "list_datasets",
    "List datasets",
    "What the source holds, by name: each dataset's kind, count and fields.",
    Kind.READ,
    True,
    needs=Capability.DATASETS,
)
READ_ROWS = Tool(
    "read_rows",
    "Read the data",
    "A dataset's rows, the first few or every one, or a file whole.",
    Kind.READ,
    True,
    needs=Capability.ROWS,
    dataset_arg="dataset",
)
CREATE_FILES = Tool(
    "create_files",
    "Create files",
    "Write a new file under the prefix; a path already held is refused.",
    Kind.CREATE,
    True,
    needs=Capability.FILES,
)
UPDATE_FILES = Tool(
    "update_files",
    "Update files",
    "Replace a file already held under the prefix.",
    Kind.UPDATE,
    True,
    needs=Capability.FILES,
)
DELETE_FILES = Tool(
    "delete_files",
    "Delete files",
    "Remove a file under the prefix.",
    Kind.DELETE,
    True,
    needs=Capability.FILES,
)
