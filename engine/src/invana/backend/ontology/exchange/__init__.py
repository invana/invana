"""Exchange formats: a model read from a file, and a version written to one.

Invana's tables are the store; every format is an exchange. A reader turns text
into a ``ModelDraft`` and an ``ImportReport``; a writer turns a version's
``Content`` into text. ``FORMATS`` maps each format to its reader and writer, so
the routes look a format up and never branch on it::

    draft, report = read(Format.LINKML, text)
    text = write(Format.LINKML, "AirRoutes", "Airports and routes", content)
    FORMATS[Format.LINKML].filename("AirRoutes", 2)     # "AirRoutes-v2.yaml"
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from invana.backend.core.errors import ValidationFailed
from invana.backend.ontology.exchange.linkml import from_linkml, to_linkml
from invana.backend.ontology.exchange.report import ImportReport
from invana.backend.ontology.models.base import Content
from invana.backend.ontology.models.store import ModelDraft

type Reader = Callable[[str], tuple[ModelDraft, ImportReport]]
type Writer = Callable[[str, str, Content], str]


class Format(StrEnum):
    """A format a model comes in from or goes out as."""

    LINKML = "linkml"


@dataclass(frozen=True)
class Exchange:
    """One format: how it reads and writes, and what its files are."""

    reader: Reader | None
    writer: Writer | None
    media_type: str
    suffix: str

    def filename(self, model: str, version: int) -> str:
        """The download name of ``model`` at ``version``."""
        return f"{model}-v{version}.{self.suffix}"


def _read_linkml(text: str) -> tuple[ModelDraft, ImportReport]:
    return from_linkml(text), ImportReport()


FORMATS: dict[Format, Exchange] = {
    Format.LINKML: Exchange(reader=_read_linkml, writer=to_linkml, media_type="application/yaml", suffix="yaml"),
}


def read(fmt: Format, text: str) -> tuple[ModelDraft, ImportReport]:
    """``text`` in ``fmt`` as a model draft and its report; ``ValidationFailed`` when ``fmt`` cannot be read."""
    reader = FORMATS[fmt].reader
    if reader is None:
        raise ValidationFailed(f"Invana writes {fmt} but does not read it.")
    return reader(text)


def write(fmt: Format, name: str, description: str, content: Content) -> str:
    """``content`` in ``fmt``; ``ValidationFailed`` when ``fmt`` cannot be written."""
    writer = FORMATS[fmt].writer
    if writer is None:
        raise ValidationFailed(f"Invana reads {fmt} but does not write it.")
    return writer(name, description, content)
