"""``Stats`` and ``Figure``: what a connection holds, as a few figures read cheaply.

Each connector family answers ``stats()`` once on its contract; the engine adds
the figures only it knows (a graph's labels covered by a published model, the
tools some role may call) and stores the result on the connection, so the
Connections list shows it without contacting any source::

    stats = await connector.stats()
    stats.has("nodes")            # False when the family has no such figure
    stats.with_figures(Figure(key="in_a_model", label="In a model", value=12))

A figure nothing produces yet is left out, never zero.
"""

from datetime import datetime

from pydantic import BaseModel, Field

from invana.backend.core.db import utcnow


class Figure(BaseModel):
    """One figure: a stable key, its label, a number or text, and a short caption."""

    key: str  # stable: nodes, datasets, tools, …
    label: str
    value: float | int | str | None
    caption: str | None = None


class Stats(BaseModel):
    """What a source holds, and when it was read."""

    figures: list[Figure]
    read_at: datetime = Field(default_factory=utcnow)

    def has(self, key: str) -> bool:
        """Whether a figure ``key`` is held."""
        return any(f.key == key for f in self.figures)

    def with_figures(self, *figures: Figure) -> Stats:
        """A copy with ``figures`` added, replacing any of the same key."""
        added = {f.key for f in figures}
        return Stats(figures=[f for f in self.figures if f.key not in added] + list(figures), read_at=self.read_at)
