"""``Registry[T]``: named things, filled from a Python entry-point group.

A package adds to a registry by declaring an entry point in its
``pyproject.toml``; nothing has to import it::

    [project.entry-points."invana.connectors"]
    neo4j = "invana_neo4j"

    connector_registry.get("neo4j")  # the InstalledConnector read from its manifest

By default an entry point is loaded (``EntryPoint.load()``); a registry that
must not import its packages passes its own ``loader``, which reads what it
needs from the entry point instead. An entry that fails to load is left out and
logged as ``registry_entry_invalid``, so one broken package never hides the rest.
"""

from collections.abc import Callable
from importlib.metadata import EntryPoint, entry_points

from invana.backend.core.errors import NotFound
from invana.backend.core.logging import get_logger

log = get_logger(__name__)


class Registry[T]:
    """Things by name, loaded once from the ``group`` entry points, or registered in code."""

    def __init__(self, group: str, noun: str, loader: Callable[[EntryPoint], T] = EntryPoint.load) -> None:
        self.group = group
        self.noun = noun  # for messages: "connector kind"
        self.loader = loader
        self._items: dict[str, T] = {}
        self._loaded = False

    def register(self, name: str, item: T) -> None:
        """Add ``item`` under ``name``; an installed entry point with the same name loses."""
        self._items[name] = item

    def _load(self) -> None:
        if self._loaded:
            return
        for entry_point in entry_points(group=self.group):
            if entry_point.name in self._items:
                continue
            try:
                self._items[entry_point.name] = self.loader(entry_point)
            except Exception as error:
                log.warning("registry_entry_invalid", group=self.group, name=entry_point.name, error=str(error))
        self._loaded = True

    def get(self, name: str) -> T:
        """Return the item named ``name``, or raise ``NotFound``."""
        self._load()
        try:
            return self._items[name]
        except KeyError:
            raise NotFound(f"No {self.noun} named {name!r} is installed.") from None

    def items(self) -> dict[str, T]:
        """Every item, by name, sorted."""
        self._load()
        return dict(sorted(self._items.items()))
