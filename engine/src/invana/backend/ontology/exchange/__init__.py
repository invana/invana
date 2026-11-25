"""Exchange formats: a model read from a file, and a version written to one.

Invana's tables are the store; every format is an exchange. A reader turns text
(and, for an ontology, the classes picked) into a ``ModelDraft`` and an
``ImportReport``; a writer turns a version's ``Content`` into text. ``FORMATS``
maps each format to its reader and writer, so the routes look a format up and
never branch on it. OWL and SHACL are RDF and write in any ``Syntax``::

    draft, report = read(Format.OWL, text, types=["Airline"])
    text = write(Format.SHACL, "AirRoutes", "Airports and routes", content, Syntax.TURTLE)
    FORMATS[Format.SHACL].filename("AirRoutes", 2, Syntax.TURTLE)     # "AirRoutes-v2.shacl.ttl"
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from rdflib import Graph

from invana.backend.core.errors import ValidationFailed
from invana.backend.ontology.exchange.linkml import from_linkml, to_linkml
from invana.backend.ontology.exchange.owl import from_owl, left_behind, to_owl
from invana.backend.ontology.exchange.rdf import MEDIA, SUFFIX, Syntax, read_rdf, serialize
from invana.backend.ontology.exchange.report import ImportReport
from invana.backend.ontology.exchange.shacl import to_shacl
from invana.backend.ontology.models.base import Content
from invana.backend.ontology.models.store import ModelDraft

type Reader = Callable[[str, list[str] | None], tuple[ModelDraft, ImportReport]]
type Writer = Callable[[str, str, Content, Syntax], str]


class Format(StrEnum):
    """A format a model comes in from or goes out as."""

    LINKML = "linkml"
    OWL = "owl"
    SHACL = "shacl"


@dataclass(frozen=True)
class Exchange:
    """One format: how it reads and writes, and what its files are called."""

    reader: Reader | None
    writer: Writer | None
    rdf: bool  # written in any Syntax; else YAML
    infix: str = ""  # between the version and the suffix: "shacl"

    def media_type(self, syntax: Syntax) -> str:
        """The download's media type."""
        return MEDIA[syntax] if self.rdf else "application/yaml"

    def filename(self, model: str, version: int, syntax: Syntax) -> str:
        """The download name of ``model`` at ``version``."""
        suffix = SUFFIX[syntax] if self.rdf else "yaml"
        return f"{model}-v{version}.{self.infix + '.' if self.infix else ''}{suffix}"


def _read_linkml(text: str, _: list[str] | None) -> tuple[ModelDraft, ImportReport]:
    return from_linkml(text), ImportReport()


def _write_linkml(name: str, description: str, content: Content, _: Syntax) -> str:
    return to_linkml(name, description, content)


def _read_owl(text: str, types: list[str] | None) -> tuple[ModelDraft, ImportReport]:
    return from_owl(read_rdf(text), types)


def _rdf_writer(build: Callable[[str, str, Content], Graph]) -> Writer:
    def write_rdf(name: str, description: str, content: Content, syntax: Syntax) -> str:
        text = serialize(build(name, description, content), syntax)
        if syntax is not Syntax.TURTLE:
            return text
        header = "".join(f"#   {item}\n" for item in left_behind(content))
        return f"# {name}, written by Invana. Not carried in this file:\n{header}\n{text}"

    return write_rdf


FORMATS: dict[Format, Exchange] = {
    Format.LINKML: Exchange(reader=_read_linkml, writer=_write_linkml, rdf=False),
    Format.OWL: Exchange(reader=_read_owl, writer=_rdf_writer(to_owl), rdf=True),
    Format.SHACL: Exchange(reader=None, writer=_rdf_writer(to_shacl), rdf=True, infix="shacl"),
}


def read(fmt: Format, text: str, types: list[str] | None = None) -> tuple[ModelDraft, ImportReport]:
    """``text`` in ``fmt`` as a model draft and its report; ``types`` picks an ontology's classes."""
    reader = FORMATS[fmt].reader
    if reader is None:
        raise ValidationFailed(f"Invana writes {fmt} but does not read it.")
    return reader(text, types)


def write(fmt: Format, name: str, description: str, content: Content, syntax: Syntax = Syntax.TURTLE) -> str:
    """``content`` in ``fmt``, an RDF format in ``syntax``."""
    writer = FORMATS[fmt].writer
    if writer is None:
        raise ValidationFailed(f"Invana reads {fmt} but does not write it.")
    return writer(name, description, content, syntax)
