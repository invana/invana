"""``ConnectorManifest``: what a connector package says about itself, in its ``manifest.yaml``.

A connector package registers its **package** as an entry point; the manifest
beside its code names everything a list of connectors shows, so listing never
imports a driver. The connector class it names is imported on first use::

    installed = read_manifest(entry_point)   # reads invana_neo4j/manifest.yaml
    installed.manifest.title                 # "Neo4j"
    installed.connector()                    # imports Neo4jConnector, once

``coming_soon()`` reads ``coming_soon.yaml``: connectors that are planned but not
built, listed so admins see them and never installable.
"""

import base64
import re
from datetime import date
from enum import StrEnum
from functools import cache, cached_property
from importlib import import_module, resources
from importlib.metadata import EntryPoint
from typing import TYPE_CHECKING, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl

if TYPE_CHECKING:
    from invana.backend.connectors.base import Connector

MANIFEST_FILE = "manifest.yaml"
MAX_ICON_BYTES = 32 * 1024
ICON_TYPES = {".svg": "image/svg+xml", ".png": "image/png"}


class Category(StrEnum):
    """Which kind of source a connector reaches."""

    GRAPH_DATABASE = "graph-database"
    SQL_DATABASE = "sql-database"  # read as datasets
    DOCUMENT_DATABASE = "document-database"  # read as datasets
    FILES = "files"  # files in a store, read as datasets
    WEB = "web"  # public web pages, extracted by a service and read as datasets
    TOOLS = "tools"  # services whose operations are called as tools
    LLM_PROVIDER = "llm-provider"  # offers LLMs to think with


class Protocol(StrEnum):
    """The query language a connector speaks."""

    CYPHER = "cypher"
    GREMLIN = "gremlin"
    SQL = "sql"  # the Postgres wire protocol
    MONGODB = "mongodb"
    S3 = "s3"  # S3 and S3-compatible stores
    MCP = "mcp"
    HTTP = "http"
    SMTP = "smtp"
    OPENAI = "openai"  # the OpenAI chat completions API and servers that copy it
    OLLAMA = "ollama"
    ANTHROPIC = "anthropic"
    CLAUDE_AGENT = "claude-agent"  # the Claude Agent SDK over the Claude Code CLI


class Capability(StrEnum):
    """What Studio may offer on a connection."""

    CHECK = "check"
    SCHEMA = "schema"
    SAMPLE = "sample"
    NEIGHBOURS = "neighbours"
    INDEXES = "indexes"  # lists, creates and drops indexes and constraints
    DATASETS = "datasets"  # lists what it holds as datasets
    ROWS = "rows"  # reads a dataset's rows
    FILES = "files"  # creates, replaces and deletes files
    TOOLS = "tools"  # lists its tools
    CALL = "call"  # calls an allowed tool
    LLMS = "llms"  # lists its LLMs and answers with one


class QuickLink(BaseModel):
    """One vendor page a person needs while filling in the form."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str = Field(min_length=1, max_length=40)
    url: HttpUrl


class ManifestLinks(BaseModel):
    """Where to read more: the vendor's documentation, and the pages listed beside the form."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    docs: HttpUrl | None = None
    quick: list[QuickLink] = Field(default_factory=list, max_length=4)


class ConnectorManifest(BaseModel):
    """The contents of a connector package's ``manifest.yaml``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest: Literal[1]
    kind: str = Field(pattern=r"^[a-z][a-z0-9-]{1,39}$")
    title: str = Field(min_length=1, max_length=60)
    summary: str = Field(min_length=1, max_length=120)
    category: Category
    protocol: Protocol
    publisher: str = Field(min_length=1, max_length=60)
    released: date  # when this connector last changed
    icon: str | None = None  # a file beside the manifest
    links: ManifestLinks = ManifestLinks()
    address: str | None = None  # the settings field shown as a connection's address
    capabilities: list[Capability]
    connector: str = Field(pattern=r"^[\w.]+:\w+$")  # module:Class


class ComingSoon(BaseModel):
    """A connector that is planned but not built: listed, never installable."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str = Field(pattern=r"^[a-z][a-z0-9-]{1,39}$")
    title: str = Field(min_length=1, max_length=60)
    summary: str = Field(min_length=1, max_length=120)
    category: Category
    protocol: Protocol


@cache
def coming_soon() -> list[ComingSoon]:
    """The connectors listed as Coming soon, from ``coming_soon.yaml`` beside this module."""
    text = (resources.files(__package__) / "coming_soon.yaml").read_text()
    return [ComingSoon.model_validate(entry) for entry in yaml.safe_load(text)]


class InstalledConnector:
    """An installed connector package: its manifest, icon and version, and its class once asked for."""

    def __init__(self, manifest: ConnectorManifest, icon: str | None, version: str | None) -> None:
        self.manifest = manifest
        self.icon = icon  # a data: URI
        self.version = version

    @cached_property
    def _connector(self) -> type[Connector]:
        from invana.backend.connectors.base import Connector  # noqa: PLC0415 - base imports this module

        module, _, name = self.manifest.connector.partition(":")
        cls = getattr(import_module(module), name)
        if not (isinstance(cls, type) and issubclass(cls, Connector)):
            raise TypeError(f"{self.manifest.connector} is not a Connector.")
        cls.config_model()  # fails loudly when the connector declares no settings
        cls.manifest = self.manifest
        return cls

    def connector(self) -> type[Connector]:
        """The connector class, imported on the first call."""
        return self._connector


def _icon(package: resources.abc.Traversable, name: str) -> str:
    suffix = re.search(r"\.[a-z]+$", name)
    kind = ICON_TYPES.get(suffix.group(0) if suffix else "")
    if kind is None:
        raise ValueError(f"The icon {name!r} is not .svg or .png.")
    data = (package / name).read_bytes()
    if len(data) > MAX_ICON_BYTES:
        raise ValueError(f"The icon {name!r} is {len(data)} bytes; the most is {MAX_ICON_BYTES}.")
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


def read_manifest(entry_point: EntryPoint) -> InstalledConnector:
    """Read the manifest of the package ``entry_point`` names, without importing its connector."""
    package = resources.files(entry_point.value)
    manifest = ConnectorManifest.model_validate(yaml.safe_load((package / MANIFEST_FILE).read_text()))
    if manifest.kind != entry_point.name:
        raise ValueError(f"The manifest says kind {manifest.kind!r}, but the entry point is {entry_point.name!r}.")
    icon = _icon(package, manifest.icon) if manifest.icon else None
    version = entry_point.dist.version if entry_point.dist else None
    return InstalledConnector(manifest, icon, version)
