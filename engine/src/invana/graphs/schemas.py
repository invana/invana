"""Pydantic request/response models for the Graph + GraphConnection APIs.

The ``Graph*`` shapes back the Graph-container surface
(``/api/v1/graphs`` + ``/api/v1/u/{username}/{graphSlug}``). The
``GraphConnection*`` shapes back the graph-scoped connection sub-resource
at ``/u/{username}/{graphSlug}/connection``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from invana.graph.types.data_elements import GraphResponse
from invana.graphs.models import GraphStatus

# Slug validation mirrors username: lowercase letters, digits, hyphens; no
# leading/trailing hyphen. Per docs/for-developers/modules/identity-and-access/spec.md slug is unique per owner.
GRAPH_SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$"
GRAPH_SLUG_MIN = 2
GRAPH_SLUG_MAX = 64


# ---------------------------------------------------------------------------
# Graph container (docs/for-developers/modules/identity-and-access/spec.md)
# ---------------------------------------------------------------------------


class GraphCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    slug: str = Field(..., min_length=GRAPH_SLUG_MIN, max_length=GRAPH_SLUG_MAX, pattern=GRAPH_SLUG_PATTERN)
    instructions: str | None = Field(default=None, max_length=10000)


class GraphUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    instructions: str | None = Field(default=None, max_length=10000)
    objectives: str | None = None
    success_criteria: str | None = None
    status: GraphStatus | None = None
    # The outermost bound
    # (docs/for-developers/modules/agents/features/concurrency-and-contention.md):
    # how many thinkings run at once here, and what happens at the ceiling.
    max_concurrent_thinkings: int | None = Field(default=None, ge=0, le=64)
    concurrency_policy: Literal["queue", "refuse"] | None = None
    # slug is not editable here — would break /u/{username}/{graphSlug} URLs.


class GraphRead(BaseModel):
    """Graph container payload — used by /api/v1/graphs and /u/{username}/{graphSlug}."""

    id: str
    slug: str
    name: str
    description: str | None
    instructions: str | None
    objectives: str | None
    success_criteria: str | None
    setup_state: dict
    status: GraphStatus
    owner_id: str
    owner_username: str
    member_count: int
    has_connection: bool
    max_concurrent_thinkings: int = 4
    concurrency_policy: str = "queue"
    created_at: datetime
    updated_at: datetime


class GraphListResponse(BaseModel):
    items: list[GraphRead]
    total: int


# ---------------------------------------------------------------------------
# Setup wizard
# ---------------------------------------------------------------------------

# Sections in the order they appear in the wizard. graph_info + instructions
# are REQUIRED (gate the modeller/explorer/query routes); skills + datasets are
# SKIPPABLE.
SETUP_SECTIONS = ("graph_info", "instructions", "skills", "datasets")
SETUP_REQUIRED = ("graph_info", "instructions")
SETUP_SKIPPABLE = ("skills", "datasets")


class SetupSectionUpdate(BaseModel):
    """POST /u/{username}/{graphSlug}/setup/{section} body.

    ``skip`` on an optional section, ``reset`` to take the skip back. There is no
    ``complete``: a section is done when the thing it asks for exists
    (docs/for-developers/modules/connect-and-model/spec.md CM8/CM9), and a person
    cannot tick it into being.
    """

    action: str = Field(..., pattern=r"^(skip|reset)$")


# ---------------------------------------------------------------------------
# GraphConnection (1:1 child of Graph)
# ---------------------------------------------------------------------------


class GraphConnectionCreate(BaseModel):
    # name/description used to live here but were redundant with the parent
    # Graph's name/description (1:1 relationship). Dropped — humans identify
    # the connection by the graph it belongs to, not by a separate label.
    uri: str = Field(..., min_length=1, max_length=2048)
    connector_class: str = Field(..., min_length=1, max_length=512)
    # Which database on the server to read (connect-a-database.md CD8). Blank/None
    # means "the connector's own default" — it is never treated as "unchanged",
    # that rule belongs to credentials alone.
    database: str | None = Field(default=None, max_length=255)
    auth: dict = Field(default_factory=dict)
    read_only: bool = False
    # Optional manually-declared DB version (docs/for-developers/modules/graph-connectors/features/capabilities.md) —
    # used as a fallback when
    # the backend can't be auto-detected (e.g. Gremlin). A successful auto-detect
    # on connect overrides it; leave blank to rely on detection.
    server_version: str | None = Field(default=None, max_length=32)


class GraphConnectionUpdate(BaseModel):
    uri: str | None = Field(default=None, min_length=1, max_length=2048)
    database: str | None = Field(default=None, max_length=255)
    auth: dict | None = None  # if provided, re-encrypts and triggers reconnect
    read_only: bool | None = None
    # connector_class is intentionally excluded — immutable once schema is seeded


class GraphConnectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    graph_id: str | None
    uri: str
    connector_class: str
    database: str | None
    read_only: bool
    status: str
    model_id: str | None
    last_health_check_at: datetime | None
    latency_ms: int | None
    created_at: datetime
    updated_at: datetime
    # auth_encrypted is intentionally excluded — credentials are never returned

    # Connector-reported capabilities, resolved server-side at response time
    # from the live connector. `capabilities` is the full set (cypher,
    # gremlin, vector_search, fulltext_index, ...); `query_languages` is the
    # cypher/gremlin subset Studio uses to drive its language selector.
    # Empty when the connector isn't currently registered with the manager.
    capabilities: list[str] = Field(default_factory=list)
    query_languages: list[str] = Field(default_factory=list)

    # Backend property-type capabilities + version compatibility
    # (docs/for-developers/modules/graph-connectors/features/capabilities.md).
    # `supported_property_types` drives the modeller's property-type dropdowns;
    # the version/compatibility fields drive the read-only safety valve + banner.
    supported_property_types: list[str] = Field(default_factory=list)
    server_version: str | None = None
    server_version_source: str | None = None
    # Always set to a concrete status in the response (defaults to "unknown").
    compatibility_status: str | None = None
    version_acknowledged: bool = False
    tested_version_range: str | None = None
    effective_read_only: bool = False


class VersionDeclareRequest(BaseModel):
    """POST/PATCH body to declare a server version when auto-detection is unavailable."""

    server_version: str = Field(..., min_length=1, max_length=32)


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1)
    parameters: dict = Field(default_factory=dict)
    timeout_ms: int = Field(default=10000, gt=0)


class QueryResponse(BaseModel):
    result_type: str  # "graph" | "tabular"
    query_language: str  # "cypher" | "gremlin"
    data: GraphResponse | None = None  # serialised nodes/edges/records when result_type="graph"
    rows: list[dict] | None = None  # raw rows when result_type="tabular"
    execution_time_ms: int
    row_count: int
