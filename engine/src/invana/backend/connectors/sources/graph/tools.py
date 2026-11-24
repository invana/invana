"""A graph's tools: what each covers on ``GraphConnector``, and who may call it by default.

Labelled once on the contract (``base.py``); every protocol base and vendor inherits them.
"""

from invana.backend.access.roles import EVERYONE, MODELLING
from invana.backend.connectors.manifest import Capability
from invana.backend.connectors.tools import Kind, Tool

READ_SCHEMA = Tool(
    "read_schema",
    "Read the schema",
    "Node labels and relationship types, with their counts and property keys.",
    Kind.READ,
    EVERYONE,
)
READ_RECORDS = Tool(
    "read_records",
    "Read records",
    "Sample nodes of a label and open a node's neighbours, inside a World when one is given.",
    Kind.READ,
    EVERYONE,
)
RUN_QUERY_PLAN = Tool(
    "run_query_plan",
    "Run a query plan",
    "Run or explain a QueryPlan compiled from a model.",
    Kind.READ,
    EVERYONE,
)
PROFILE_DATA = Tool(
    "profile_data",
    "Profile the data",
    "Value kinds, joins, distinct values, repeats and rule violations, counted in the database.",
    Kind.READ,
    MODELLING,
)
LIST_INDEXES = Tool(
    "list_indexes",
    "List indexes",
    "Indexes and uniqueness constraints on node labels.",
    Kind.READ,
    MODELLING,
    needs=Capability.INDEXES,
)
CHANGE_INDEXES = Tool(
    "change_indexes",
    "Change indexes",
    "Create and drop indexes and uniqueness constraints: one decision about the database's schema.",
    Kind.UPDATE,
    MODELLING,
    needs=Capability.INDEXES,
)
