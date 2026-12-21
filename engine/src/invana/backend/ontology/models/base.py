"""Models, their versions, and the node and edge types a version declares.

A model belongs to a Graph and changes through versions: at most one ``draft``
(the only one that changes), at most one ``active`` (what the rest of Invana
reads) and any number of ``retired`` ones. A node or edge type carries a
lineage ``key`` that stays the same across versions, so a diff, a stitch or a
hidden type follows it through renames.

A type's properties are a JSON list of ``Property``; ``Content`` is a version's
types as plain shapes, which validation, diffs, LinkML and the API all read. A
type and a property each carry a ``Status`` (``approved`` by default; a
``deprecated`` one is warned of, never refused) and ``Tags``, which a policy's ``tag:``
target reaches; a type's tags reach its properties and its subtypes'::

    content = Content(node_types=[NodeTypeShape(name="airport", properties=[Property(name="code", key=True)])])
"""

import builtins
import re
import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import Enum, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, HasCreatedAt, HasId, HasTimestamps

NAME = r"^[A-Za-z_][A-Za-z0-9_]{0,62}$"  # a model, type or property name
TAG = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")  # a tag: pii, financial, reference-data
MAX_TAGS = 16


class Status(StrEnum):
    """Where a type or property stands: a label for people; ``deprecated`` is warned of, never refused."""

    PROPOSED = "proposed"
    APPROVED = "approved"
    DEPRECATED = "deprecated"


def _tags(tags: list[str]) -> list[str]:
    """Tags checked, de-duplicated and sorted, so the same tags always diff the same."""
    bad = [t for t in tags if not TAG.match(t)]
    if bad:
        raise ValueError(f"{bad[0]!r} is not a tag: lowercase letters, digits, - and _, starting with a letter.")
    found = sorted(set(tags))
    if len(found) > MAX_TAGS:
        raise ValueError(f"At most {MAX_TAGS} tags.")
    return found


Tags = Annotated[list[str], AfterValidator(_tags)]


class VersionState(StrEnum):
    """Where a version is in its life."""

    DRAFT = "draft"
    ACTIVE = "active"
    RETIRED = "retired"


PROVENANCE = "_inv_"  # the keys a load stamps on what it writes; no property is stored under one


def is_provenance(key: str) -> bool:
    """Whether a database key is one of the ``_inv_*`` keys a load stamps on what it writes."""
    return key.startswith(PROVENANCE)


class Range(StrEnum):
    """What a property holds."""

    STRING = "string"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    DATE = "date"
    DATETIME = "datetime"
    POINT = "point"
    MONEY = "money"
    ENUM = "enum"


class IndexChoice(StrEnum):
    """The index a property asks for; created in the database on publish."""

    NONE = "none"
    RANGE = "range"
    TEXT = "text"
    POINT = "point"


class Constraint(BaseModel):
    """Bounds on a property's values: a range, or a list of allowed values."""

    model_config = ConfigDict(extra="forbid")

    min: float | str | None = None
    max: float | str | None = None
    values: list[str] | None = None


class Property(BaseModel):
    """A typed field of a node or edge type, and the key it maps to in the database."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME)
    property: str | None = None  # the key in the database; the name when absent
    range: Range = Range.STRING
    values: list[str] = []  # an enum's values
    key: bool = False  # identifies the node; one per node type
    required: bool = False
    unique: bool = False
    multivalued: bool = False
    index: IndexChoice = IndexChoice.NONE
    constraint: Constraint | None = None
    description: str = ""
    iri: str | None = None  # the ontology property it was read from
    status: Status = Status.APPROVED
    tags: Tags = []

    @builtins.property  # the field above is named ``property``
    def db_key(self) -> str:
        """The key this property is stored under in the database."""
        return self.property or self.name


class Geo(BaseModel):
    """Where a node type's nodes are: the names of its latitude and longitude properties."""

    lat: str | None = None
    lon: str | None = None


class NodeTypeShape(BaseModel):
    """A node type as plain data."""

    key: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str = Field(pattern=NAME)
    label: str | None = None  # the label in the database; the name when absent
    description: str = ""
    iri: str | None = None  # the ontology class it was read from
    extends: uuid.UUID | None = None  # the parent node type's key, in the same version
    abstract: bool = False  # no nodes of its own, only its subtypes'
    geo: Geo | None = None  # the properties that place a node on a map
    status: Status = Status.APPROVED
    tags: Tags = []  # reach each of its properties, own and inherited, and its subtypes'
    properties: list[Property] = []

    @property
    def db_label(self) -> str:
        """The label this type is stored under in the database."""
        return self.label or self.name


class EdgeTypeShape(BaseModel):
    """An edge type as plain data, its ends by node type key."""

    key: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str = Field(pattern=NAME)
    type: str | None = None  # the relationship type in the database; the name when absent
    source_key: uuid.UUID
    target_key: uuid.UUID
    description: str = ""
    iri: str | None = None  # the ontology property it was read from
    status: Status = Status.APPROVED
    tags: Tags = []  # reach each of its properties
    properties: list[Property] = []

    @property
    def db_type(self) -> str:
        """The relationship type this edge type is stored under in the database."""
        return self.type or self.name


class Content(BaseModel):
    """A version's node and edge types."""

    node_types: list[NodeTypeShape] = []
    edge_types: list[EdgeTypeShape] = []

    def node_type(self, key: uuid.UUID) -> NodeTypeShape | None:
        """The node type with ``key``, if this version has it."""
        return next((t for t in self.node_types if t.key == key), None)

    def node_type_named(self, name: str) -> NodeTypeShape | None:
        """The node type named ``name``, if this version has it."""
        return next((t for t in self.node_types if t.name == name), None)


class Model(HasId, HasTimestamps, Base):
    """A named set of node and edge types in a Graph."""

    __tablename__ = "ontology_models"
    __table_args__ = (UniqueConstraint("graph_id", "name"),)

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]  # unique per Graph
    description: Mapped[str] = mapped_column(default="")
    drift: Mapped[int | None]  # this model's findings at the last drift check
    hue: Mapped[int]  # 1 to 8: its slot in the theme's categorical ramp, given at creation, never changed


class ModelVersion(HasId, HasCreatedAt, Base):
    """One state of a model."""

    __tablename__ = "ontology_model_versions"
    __table_args__ = (
        UniqueConstraint("model_id", "number"),
        Index(
            "uq_ontology_model_versions_one_active",
            "model_id",
            unique=True,
            postgresql_where=text("state = 'active'"),
        ),
        Index(
            "uq_ontology_model_versions_one_draft",
            "model_id",
            unique=True,
            postgresql_where=text("state = 'draft'"),
        ),
    )

    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), index=True)
    number: Mapped[int]  # 1, 2, … per model
    state: Mapped[VersionState] = mapped_column(
        Enum(VersionState, name="ontology_version_state", values_callable=lambda e: [m.value for m in e])
    )
    note: Mapped[str] = mapped_column(default="")  # the publisher's
    published_at: Mapped[datetime | None]
    published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # who made it: started the draft, created the model, imported or drafted it; null before it was kept
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    edited_at: Mapped[datetime | None]  # a draft's last edit
    changes: Mapped[int] = mapped_column(default=0, server_default=text("0"))  # a draft's diff against the active
    drafted: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # a v1 drafted from the data: what was read and why


def _status_enum() -> Enum:
    return Enum(Status, name="ontology_status", values_callable=lambda e: [m.value for m in e])


class NodeType(HasId, Base):
    """A node type in one version."""

    __tablename__ = "ontology_node_types"
    __table_args__ = (UniqueConstraint("version_id", "name"), UniqueConstraint("version_id", "key"))

    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ontology_model_versions.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[uuid.UUID]  # lineage, the same across versions
    name: Mapped[str]
    label: Mapped[str | None]  # in the database; the name when null
    description: Mapped[str] = mapped_column(default="")
    iri: Mapped[str | None]  # the ontology class an import read it from
    extends: Mapped[uuid.UUID | None]  # the parent node type's key in the same version
    abstract: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    geo: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # {lat, lon}: property names
    status: Mapped[Status] = mapped_column(_status_enum(), default=Status.APPROVED, server_default="approved")
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    properties: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)

    def shape(self) -> NodeTypeShape:
        """This row as plain data."""
        return NodeTypeShape(
            key=self.key,
            name=self.name,
            label=self.label,
            description=self.description,
            iri=self.iri,
            extends=self.extends,
            abstract=self.abstract,
            geo=Geo.model_validate(self.geo) if self.geo else None,
            status=self.status,
            tags=self.tags,
            properties=[Property.model_validate(p) for p in self.properties],
        )


class EdgeType(HasId, Base):
    """An edge type in one version, between two of its node types."""

    __tablename__ = "ontology_edge_types"
    __table_args__ = (UniqueConstraint("version_id", "name"), UniqueConstraint("version_id", "key"))

    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ontology_model_versions.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[uuid.UUID]  # lineage
    name: Mapped[str]
    type: Mapped[str | None]  # in the database; the name when null
    source_key: Mapped[uuid.UUID]  # a node type key in the same version
    target_key: Mapped[uuid.UUID]
    description: Mapped[str] = mapped_column(default="")
    iri: Mapped[str | None]  # the ontology property an import read it from
    status: Mapped[Status] = mapped_column(_status_enum(), default=Status.APPROVED, server_default="approved")
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    properties: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)

    def shape(self) -> EdgeTypeShape:
        """This row as plain data."""
        return EdgeTypeShape(
            key=self.key,
            name=self.name,
            type=self.type,
            source_key=self.source_key,
            target_key=self.target_key,
            description=self.description,
            iri=self.iri,
            status=self.status,
            tags=self.tags,
            properties=[Property.model_validate(p) for p in self.properties],
        )


def dump_properties(properties: list[Property]) -> list[dict[str, Any]]:
    """Properties as JSON for a ``properties`` column, without unset defaults."""
    return [p.model_dump(mode="json", exclude_defaults=True) | {"name": p.name} for p in properties]
