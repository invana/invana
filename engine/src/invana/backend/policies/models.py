"""The tables behind Access policies and the step log.

A **policy** is a named set of levels over models, file paths and tools, install-wide. Attached to an agent it is
that agent's **job**; attached to an LLM provider or an MCP server it is that destination's **cap**. Nothing sees
anything until a policy is attached::

    policy = AccessPolicy(name="Records finder")
    PolicyModel(policy_id=policy.id, graph_id=graph.id, model_id=model.id, default_level=Level.METADATA_ONLY)
    PolicyField(policy_id=policy.id, graph_id=graph.id, target="Care.Patient.name", level=Level.MASKED)
    PolicyAttachment(policy_id=policy.id, agent_id=agent.id, kind=AttachedAs.JOB)

Every LLM call, tool call, query and file read or write an agent makes is one **step**, written before it is sent
(``RunStep``), with one ``StepField`` row per field it carried. ``StepField`` is partitioned by ``day`` so old days
are dropped whole; ``StepFieldDaily`` is the roll-up the Dashboard and Check access read. What was sent
(``StepText``) and the stand-ins' real values (``StandIn``) are stored encrypted.

The built-in policy **Metadata only** (``STARTER``) covers every model of every Graph at Metadata only, without rows,
and is the job of each person's built-in Assistant agent.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Index, LargeBinary, UniqueConstraint
from sqlalchemy.dialects.postgresql import CIDR, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, HasCreatedAt, HasId, HasTimestamps

STARTER = "Metadata only"  # the built-in policy's name


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class Level(StrEnum):
    """How much of one field a reader gets, lowest first."""

    SEALED = "sealed"  # nothing, and the agent's reads never use it: no filter, sort, group or count on it
    HIDDEN = "hidden"  # nothing, not even the name
    METADATA_ONLY = "metadata_only"  # the name and kind, never a value
    MASKED = "masked"  # a stand-in per value
    READABLE = "readable"  # the value as stored

    @property
    def unnamed(self) -> bool:
        """Whether the LLM may not even know the field is there: Sealed or Hidden."""
        return self in (Level.SEALED, Level.HIDDEN)


LEVELS = list(Level)  # in order: a lower index is stricter


def lowest(*levels: Level) -> Level:
    """The strictest of ``levels``."""
    return min(levels, key=LEVELS.index)


class FileAccess(StrEnum):
    """How much of one path."""

    NONE = "none"
    READ = "read"
    READ_WRITE = "read_write"


class AttachedAs(StrEnum):
    """What a policy is to what it is attached to."""

    JOB = "job"  # an agent's
    CAP = "cap"  # an LLM provider's or MCP server's


class Mode(StrEnum):
    """What a job lets one tool do, strictest first."""

    DENY = "deny"  # refused, back to the LLM
    ASK = "ask"  # the person decides each call
    ALLOW = "allow"  # runs as the person


MODES = list(Mode)  # in order: a lower index is stricter


class StepKind(StrEnum):
    """What one step of a run did."""

    LLM = "llm"
    TOOL = "tool"
    QUERY = "query"
    FILE_READ = "file_read"
    FILE_WRITE = "file_write"
    FILE_UNDO = "file_undo"  # the person putting back what an agent's write replaced


class StepState(StrEnum):
    """Where a step is."""

    OPEN = "open"  # written, not yet sent
    SENT = "sent"
    REFUSED = "refused"
    FAILED = "failed"


class AccessPolicy(HasId, HasTimestamps, Base):
    """A named set of levels over models, file paths and tools; its person's, or the install's built-in."""

    __tablename__ = "access_policies"
    __table_args__ = (
        UniqueConstraint("owner_id", "name"),
        CheckConstraint("builtin = (owner_id IS NULL)", name="owner"),
    )

    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )  # null only for the built-in
    name: Mapped[str] = mapped_column()  # unique per person
    note: Mapped[str] = mapped_column(default="")
    builtin: Mapped[bool] = mapped_column(default=False)  # true only for Metadata only
    version: Mapped[int] = mapped_column(default=1)  # rises on every change
    drafted_for: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL")
    )  # the agent whose instructions it was made from; null: made by hand


class PolicyModel(HasId, Base):
    """A model a policy covers, and the level of its fields not listed."""

    __tablename__ = "policy_models"
    __table_args__ = (UniqueConstraint("policy_id", "model_id"),)

    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("access_policies.id", ondelete="CASCADE"))
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"))
    default_level: Mapped[Level] = mapped_column(_enum(Level, "policy_level"), default=Level.METADATA_ONLY)


class PolicyField(HasId, Base):
    """A field whose level differs from its model's default."""

    __tablename__ = "policy_fields"
    __table_args__ = (UniqueConstraint("policy_id", "graph_id", "target"),)

    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("access_policies.id", ondelete="CASCADE"))
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    target: Mapped[str]  # Model.Type.field or tag:<tag>
    level: Mapped[Level] = mapped_column(_enum(Level, "policy_level"))


class PolicyRecords(HasId, Base):
    """Which records of one type a policy reaches; a record outside the filter is Hidden."""

    __tablename__ = "policy_records"
    __table_args__ = (UniqueConstraint("policy_id", "graph_id", "type"),)

    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("access_policies.id", ondelete="CASCADE"))
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    type: Mapped[str]  # Model.Type
    filter: Mapped[dict[str, Any]] = mapped_column(JSONB)  # a QueryPlan filter


class PolicyPath(HasId, Base):
    """A path of a file store and how much of it a policy reaches."""

    __tablename__ = "policy_paths"
    __table_args__ = (UniqueConstraint("policy_id", "connection_id", "path"),)

    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("access_policies.id", ondelete="CASCADE"))
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"), index=True)
    path: Mapped[str]  # a glob
    access: Mapped[FileAccess] = mapped_column(_enum(FileAccess, "policy_file_access"))


class PolicyTool(HasId, Base):
    """One tool a policy names, with its mode: an MCP server's, or one of Invana's own."""

    __tablename__ = "policy_tools"
    __table_args__ = (UniqueConstraint("policy_id", "connection_id", "tool", postgresql_nulls_not_distinct=True),)

    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("access_policies.id", ondelete="CASCADE"))
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), index=True
    )  # the MCP server; null for one of Invana's own tools
    tool: Mapped[str]
    mode: Mapped[Mode] = mapped_column(_enum(Mode, "policy_tool_mode"), default=Mode.DENY)


class PolicyAttachment(HasId, HasCreatedAt, Base):
    """A policy as an agent's job or a destination's cap: one job per agent, one cap per connection."""

    __tablename__ = "policy_attachments"
    __table_args__ = (
        CheckConstraint(
            "(\"as\" = 'job' AND agent_id IS NOT NULL AND connection_id IS NULL)"
            " OR (\"as\" = 'cap' AND connection_id IS NOT NULL AND agent_id IS NULL)",
            name="one_side",
        ),
    )

    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("access_policies.id", ondelete="RESTRICT"), index=True)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), unique=True)
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), unique=True
    )
    kind: Mapped[AttachedAs] = mapped_column("as", _enum(AttachedAs, "policy_attached_as"))


class PrivateNetwork(Base):
    """A network the install counts as Private, beside loopback and the private ranges."""

    __tablename__ = "private_networks"

    cidr: Mapped[str] = mapped_column(CIDR, primary_key=True)
    label: Mapped[str] = mapped_column(default="")


class RunStep(HasId, HasCreatedAt, Base):
    """One step of a run, written before it is sent."""

    __tablename__ = "run_steps"
    __table_args__ = (Index("ix_run_steps_created_at", "created_at"),)

    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assistant_sessions.id", ondelete="SET NULL"), index=True
    )  # null: an API call, or the session is gone
    turn_n: Mapped[int | None]
    board_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("boards.id", ondelete="SET NULL"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), index=True)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("graphs.id", ondelete="SET NULL"))
    kind: Mapped[StepKind] = mapped_column(_enum(StepKind, "run_step_kind"))
    connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("connections.id", ondelete="SET NULL"))
    name: Mapped[str]  # the LLM or the tool
    job_policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("access_policies.id", ondelete="SET NULL"))
    cap_policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("access_policies.id", ondelete="SET NULL"))
    private: Mapped[bool | None]  # the destination's label; null for a query
    state: Mapped[StepState] = mapped_column(_enum(StepState, "run_step_state"), default=StepState.OPEN)
    refusal: Mapped[str | None]  # access.* code when refused
    refusal_detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the policy, side and target
    rows: Mapped[int | None]  # rows a query step answered, files a list answered; null for any other kind
    tokens_in: Mapped[int] = mapped_column(default=0)
    tokens_out: Mapped[int] = mapped_column(default=0)
    took_ms: Mapped[float] = mapped_column(default=0.0)


class StepField(Base):
    """One field a step carried, at the level it was sent; partitioned by ``day``."""

    __tablename__ = "step_fields"
    __table_args__ = ({"postgresql_partition_by": "RANGE (day)"},)

    step_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("run_steps.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    target: Mapped[str] = mapped_column(primary_key=True)  # Model.Type.field
    graph_id: Mapped[uuid.UUID | None]
    level: Mapped[Level] = mapped_column(_enum(Level, "policy_level"))
    stand_ins: Mapped[int] = mapped_column(default=0)  # values sent as stand-ins


class StepFieldDaily(HasId, Base):
    """Steps per day, destination, agent and field at one level: what the Dashboard and Check access read."""

    __tablename__ = "step_fields_daily"
    __table_args__ = (
        UniqueConstraint(
            "day",
            "graph_id",
            "agent_id",
            "connection_id",
            "private",
            "target",
            "level",
            name="uq_step_fields_daily_key",
            postgresql_nulls_not_distinct=True,
        ),
    )

    day: Mapped[date] = mapped_column(index=True)
    graph_id: Mapped[uuid.UUID | None]
    agent_id: Mapped[uuid.UUID | None]
    connection_id: Mapped[uuid.UUID | None]
    private: Mapped[bool | None]  # the destination's label when sent
    target: Mapped[str]
    level: Mapped[Level] = mapped_column(_enum(Level, "policy_level"))
    steps: Mapped[int] = mapped_column(default=0)


class StepText(Base):
    """What a step sent, as it left: each value real or as its stand-in; with a query's, the Readable values it
    answered the LLM. Encrypted, and cleared with its conversation."""

    __tablename__ = "step_texts"

    step_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("run_steps.id", ondelete="CASCADE"), primary_key=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assistant_sessions.id", ondelete="CASCADE"), index=True
    )  # its conversation: deleting it clears the text
    text: Mapped[bytes] = mapped_column(LargeBinary)


class StandIn(HasCreatedAt, Base):
    """One stand-in of one session and its real value, encrypted; never leaves the engine."""

    __tablename__ = "stand_ins"
    __table_args__ = (UniqueConstraint("session_id", "digest"),)

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assistant_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    token: Mapped[str] = mapped_column(primary_key=True)  # PERSON_NAME_1
    target: Mapped[str]  # the Model.Type.field it stands for
    digest: Mapped[str]  # keyed hash of the value, to find its stand-in again
    value: Mapped[bytes] = mapped_column(LargeBinary)


class InstallKey(HasId, HasCreatedAt, Base):
    """A key pair that signs evidence packs."""

    __tablename__ = "install_keys"

    public_key: Mapped[str]  # PEM
    private_key: Mapped[bytes] = mapped_column(LargeBinary)  # encrypted PEM


class FileUndo(HasCreatedAt, Base):
    """What a path held before an agent's write, so the person can put it back; kept ``UNDO_DAYS``."""

    __tablename__ = "file_undo"

    step_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("run_steps.id", ondelete="CASCADE"), primary_key=True)
    before: Mapped[bytes | None] = mapped_column(LargeBinary)  # encrypted; null: the write made a new file
    after_digest: Mapped[str]  # SHA-256 of what the agent wrote
    undone_at: Mapped[datetime | None]
