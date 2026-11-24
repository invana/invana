"""Tools: the one unit of access to a connection, and the features that need them.

Every operation on a connection is a tool. A built-in tool is a constant, written
once beside its connector family, and labels the contract methods it covers::

    READ_SCHEMA = Tool("read_schema", "Read the schema", "Node labels and ...", Kind.READ, EVERYONE)

    class GraphConnector(Connector):
        @tool(READ_SCHEMA)
        @abstractmethod
        async def schema(self) -> GraphSchema: ...

A label changes nothing about the method; ``tool_of`` finds it up the class chain,
so a protocol base or a vendor that overrides ``schema`` keeps its tool without a
label of its own. A tool connector's ``call(name, ...)`` is labelled by its
argument (``by_name``). A tool is one verb (``Kind``) on one resource; one that
says it cannot be put back is marked ``destructive``, a warning shown beside its switches.

A feature that calls a connection declares the tools it needs, and its function
is marked so they are all checked before it starts::

    DRAFT_FROM_DATA = Feature("draft_from_data", "Draft a model from the data", (READ_SCHEMA, PROFILE_DATA))

    @feature(DRAFT_FROM_DATA)
    async def draft_from_data(graph: Guarded, ...): ...

A feature whose tools depend on its input declares them ``per_run``, and asks for
the ones this run calls as soon as it knows them, before it changes anything::

    LOAD_DATA = Feature("load_data", "Load data", (READ_RECORDS,), per_run=(CREATE_RECORDS, UPDATE_RECORDS))

    @feature(LOAD_DATA)
    async def run_load(graph: Guarded, ...):
        graph.require(CREATE_RECORDS)  # refused here, naming the tool, if the role lacks it

Enforcement is the guard's (``guard.py``); this module only declares.
"""

from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum
from functools import wraps
from typing import Any

from invana.backend.access.roles import NOBODY, Role
from invana.backend.connectors.base import Connector
from invana.backend.connectors.manifest import Capability

LABEL = "__tool__"
BY_NAME = "__tool_by_name__"


class Kind(StrEnum):
    """The verb a tool is: what calling it does to the source."""

    READ = "read"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"


@dataclass(frozen=True, eq=False)
class Tool:
    """One unit of access: a named operation, what it does, and who may call it by default."""

    name: str  # stable; role switches are stored under it
    title: str
    description: str
    kind: Kind
    default_roles: frozenset[Role] = field(default=NOBODY)
    destructive: bool = False  # says it cannot be put back: a warning, not a limit
    needs: Capability | None = None  # a connector without it does not offer the tool
    input_schema: dict[str, Any] | None = None  # for a tool called by name
    dataset_arg: str | None = None  # the argument naming the dataset it reads; recorded with each call
    llm_arg: str | None = None  # the argument naming the LLM it calls; checked against its switches, recorded

    def __hash__(self) -> int:
        return hash(self.name)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Tool) and other.name == self.name


def tool[F: Callable[..., Any]](t: Tool) -> Callable[[F], F]:
    """Label a contract method with the tool it belongs to; the method itself is unchanged."""

    def label(method: F) -> F:
        setattr(method, LABEL, t)
        return method

    return label


def by_name[F: Callable[..., Any]](method: F) -> F:
    """Label a tool connector's ``call(name, arguments)``: its tool is the one ``tools()`` names ``name``."""
    setattr(method, BY_NAME, True)
    return method


def tool_of(cls: type, name: str) -> Tool | None:
    """The tool of ``cls.<name>``: the nearest label up the class chain."""
    for klass in cls.__mro__:
        member = vars(klass).get(name)
        if member is not None and (label := getattr(member, LABEL, None)) is not None:
            return label
    return None


def called_by_name(cls: type, name: str) -> bool:
    """Whether ``cls.<name>`` is a call whose tool is chosen by its ``name`` argument."""
    return any(getattr(vars(klass).get(name), BY_NAME, False) for klass in cls.__mro__)


def tools_of(cls: type, capabilities: set[Capability]) -> dict[Tool, list[str]]:
    """Every built-in tool ``cls`` offers with ``capabilities``, and the methods it covers."""
    found: dict[Tool, list[str]] = {}
    for name in sorted(dir(cls)):
        t = tool_of(cls, name)
        if t is not None and (t.needs is None or t.needs in capabilities):
            found.setdefault(t, []).append(name)
    return found


@dataclass(frozen=True, eq=False)
class Feature:
    """Something Invana does with a connection, and every tool it calls."""

    name: str
    title: str
    needs: tuple[Tool, ...]  # checked before it starts
    per_run: tuple[Tool, ...] = ()  # checked when a run asks for them, through ``Guarded.require``

    def __post_init__(self) -> None:
        _features[self.name] = self


_features: dict[str, Feature] = {}
current_feature: ContextVar[Feature | None] = ContextVar("current_feature", default=None)
granted: ContextVar[frozenset[Tool]] = ContextVar("granted", default=frozenset())  # this run's ``per_run`` tools


def features() -> list[Feature]:
    """Every declared feature, by name."""
    return [_features[name] for name in sorted(_features)]


def used_by(t: Tool) -> list[Feature]:
    """The features that need ``t``, before they start or on some runs."""
    return [f for f in features() if t in f.needs or t in f.per_run]


def feature[F: Callable[..., Any]](f: Feature) -> Callable[[F], F]:
    """Mark a feature's function: every tool it needs is checked first, and while it runs it may call no other.

    The function takes its guarded connectors as arguments, or ``None`` when a source has no installed
    connector (then there is nothing to check); the mark finds them there. A feature reaching several
    connections (a load reads a file and writes a graph) has each checked for the needed tools it offers.
    A bare connector is a ``TypeError``.
    """

    def mark(function: F) -> F:
        @wraps(function)
        async def run(*args: Any, **kwargs: Any) -> Any:
            from invana.backend.connectors.guard import Guarded  # noqa: PLC0415 - the guard imports this module

            given = (*args, *kwargs.values())
            if any(isinstance(a, Connector) for a in given):
                raise TypeError(f"{f.title} was given a connector without its guard.")
            for guarded in (a for a in given if isinstance(a, Guarded)):
                offered = tools_of(type(guarded.connector), set(guarded.connector.manifest.capabilities))
                guarded.access.require_all([t for t in f.needs if t in offered], feature=f)
            token, run_token = current_feature.set(f), granted.set(frozenset())
            try:
                return await function(*args, **kwargs)
            finally:
                granted.reset(run_token)
                current_feature.reset(token)

        return run  # type: ignore[return-value]

    return mark
