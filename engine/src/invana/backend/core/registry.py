"""``Registry[T]``: named things, filled from a Python entry-point group.

A package adds to a registry by declaring an entry point in its
``pyproject.toml``; nothing has to import it::

    [project.entry-points."invana.connectors"]
    neo4j = "invana_neo4j:Neo4jConnector"

    connector_registry.get("neo4j")  # Neo4jConnector
"""

from importlib.metadata import entry_points

from invana.backend.core.errors import NotFound


class Registry[T]:
    """Things by name, loaded once from the ``group`` entry points, or registered in code."""

    def __init__(self, group: str, noun: str) -> None:
        self.group = group
        self.noun = noun  # for messages: "connector kind"
        self._items: dict[str, T] = {}
        self._loaded = False

    def register(self, name: str, item: T) -> None:
        """Add ``item`` under ``name``; an installed entry point with the same name loses."""
        self._items[name] = item

    def _load(self) -> None:
        if not self._loaded:
            for entry_point in entry_points(group=self.group):
                self._items.setdefault(entry_point.name, entry_point.load())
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
