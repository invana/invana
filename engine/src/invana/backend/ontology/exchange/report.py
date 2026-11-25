"""What an import read and what it left behind, in one shape for every format.

A reader fills an ``ImportReport`` as it goes; each list keeps the first
``MAX_LISTED`` notes and counts them all, so a large ontology answers with a
readable report and the true totals::

    report = ImportReport()
    report.skipped.add(subject="Place.geo", kind="range", message="A mix of GeoCoordinates and GeoShape.")
    report.skipped.count        # 1
"""

from pydantic import BaseModel, Field

#: Notes kept per list; ``count`` beside them is the whole.
MAX_LISTED = 200


class Note(BaseModel):
    """One thing an import did or did not do."""

    subject: str  # a type or Type.property
    kind: str  # picked, pulled_in, range, restriction …
    message: str
    iri: str | None = None


class NoteList(BaseModel):
    """Notes of one kind: the first ``MAX_LISTED`` of them, and how many in all."""

    items: list[Note] = []
    count: int = 0

    def add(self, *, subject: str, kind: str, message: str, iri: str | None = None) -> None:
        """Count a note, and keep it while the list has room."""
        self.count += 1
        if len(self.items) < MAX_LISTED:
            self.items.append(Note(subject=subject, kind=kind, message=message, iri=iri))


class ImportReport(BaseModel):
    """The types an import brought, what it skipped, and what it noted."""

    classes: list[str] = []  # every class an ontology declares, by local name, for a picker; empty for LinkML
    types: NoteList = Field(default_factory=NoteList)
    skipped: NoteList = Field(default_factory=NoteList)
    notes: NoteList = Field(default_factory=NoteList)
