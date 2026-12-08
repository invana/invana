"""``Connector``: the contract every source kind fulfils.

A subclass is named by its package's manifest (``manifest``, set when the class
is loaded) and declares its settings once, as the type of ``config``::

    class CypherConnector(GraphConnector):
        config: CypherConnectionSettings

``config_model()`` reads that annotation, so the engine validates settings and
draws the form from ``CypherConnectionSettings`` while the connector reads ``self.config``
typed. ``SecretStr`` fields are the secrets, stored encrypted and never returned.
``open`` and ``close`` start and stop its driver; ``check`` reports whether the
source answers and never raises; ``stats`` reads what it holds as a few figures,
each family once on its contract (``stats.py``). A kind whose connections sign
in with OAuth sets ``oauth``; the pool then hands its connector ``tokens``, which
gives the access token to send and refreshes it. A kind that keeps files of its own sets ``keeps_files``; the pool
hands its connector a ``folder`` in its owner's storage (``folder.py``).
"""

import time
from abc import ABC, abstractmethod
from annotationlib import Format, ForwardRef, get_annotations
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, Self

from pydantic import BaseModel, SecretStr

from invana.backend.connectors.manifest import ConnectorManifest
from invana.backend.connectors.stats import Stats
from invana.backend.core.logging import get_logger

if TYPE_CHECKING:
    from invana.backend.connectors.folder import Folder

log = get_logger(__name__)


class ConnectionCheck(BaseModel):
    """Whether a source answered, which version it runs, and how long it took."""

    ok: bool
    version: str | None = None
    latency_ms: float | None = None
    error: str | None = None


def secret_fields(config: type[BaseModel]) -> set[str]:
    """The names of ``config``'s ``SecretStr`` fields."""
    return {name for name, field in config.model_fields.items() if SecretStr in _types(field.annotation)}


def _types(annotation: Any) -> tuple[Any, ...]:
    return getattr(annotation, "__args__", None) or (annotation,)


def split_config(config: BaseModel) -> tuple[dict[str, Any], dict[str, str]]:
    """Split a validated config into its public settings and its secrets (as plain strings)."""
    secrets = secret_fields(type(config))
    public = config.model_dump(mode="json", exclude=secrets)
    hidden = {
        name: value.get_secret_value() for name in secrets if isinstance(value := getattr(config, name), SecretStr)
    }
    return public, hidden


class AccessTokens(Protocol):
    """Where a signed-in connector gets its access token."""

    async def token(self) -> str:
        """The access token to send, refreshed first when it is about to expire."""
        ...

    async def refresh(self, spent: str) -> str:
        """A new access token after ``spent`` was refused; ``SourceRefused`` when the sign-in cannot be renewed."""
        ...


class Connector(ABC):
    """One kind of data source, and an open handle to one instance of it."""

    manifest: ClassVar[ConnectorManifest]  # set by InstalledConnector.connector()
    oauth: ClassVar[bool] = False  # its connections sign in with OAuth
    keeps_files: ClassVar[bool] = False  # it keeps files of its own: the pool gives it a ``Folder``
    config: BaseModel  # a subclass narrows it to its settings model

    def __init__(self, config: BaseModel) -> None:
        self.config = config
        self.tokens: AccessTokens | None = None  # set by the pool for an oauth kind that is signed in
        self.folder: Folder | None = None  # set by the pool for a kind that keeps files

    @classmethod
    def config_model(cls) -> type[BaseModel]:
        """The settings model: the type of the nearest ``config`` annotation; ``TypeError`` when none names one."""
        for klass in cls.__mro__:
            annotation = get_annotations(klass, format=Format.FORWARDREF).get("config")
            if isinstance(annotation, ForwardRef):
                annotation = annotation.evaluate(owner=klass)
            if isinstance(annotation, type) and issubclass(annotation, BaseModel) and annotation is not BaseModel:
                return annotation
        raise TypeError(f"{cls.__name__} declares no settings; annotate `config: <a Pydantic model>`.")

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> Self:
        """Build a connector from settings and secrets in one dict; raises ``pydantic.ValidationError``."""
        return cls(cls.config_model().model_validate(values))

    @abstractmethod
    async def open(self) -> None:
        """Start the driver."""

    @abstractmethod
    async def close(self) -> None:
        """Stop the driver and release its connections."""

    @abstractmethod
    async def version(self) -> str | None:
        """Ask the source for its version; raises if it cannot be reached."""

    async def check(self) -> ConnectionCheck:
        """Report whether the source answers. Never raises."""
        started = time.perf_counter()
        try:
            version = await self.version()
        except Exception as error:
            log.info("connection_check_failed", kind=self.manifest.kind, error=str(error))
            return ConnectionCheck(ok=False, error=str(error) or type(error).__name__)
        return ConnectionCheck(ok=True, version=version, latency_ms=round((time.perf_counter() - started) * 1000, 1))

    async def stats(self) -> Stats:
        """What the source holds, read cheaply; a family overrides it, and a source that does not answer raises."""
        return Stats(figures=[])
