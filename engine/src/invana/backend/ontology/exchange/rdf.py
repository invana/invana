"""RDF text in and out: Turtle, N-Triples, JSON-LD and RDF/XML through rdflib.

The engine **never fetches**: the text arrives in the request, and a JSON-LD
document whose ``@context`` names a remote URL is refused before rdflib could go
and get it. The syntax is detected from how the text starts: ``{`` or ``[``
JSON-LD; ``<?xml``, ``<!`` or ``<rdf:RDF`` RDF/XML; anything else Turtle
(N-Triples, which starts ``<http…``, is Turtle). A parse
error is a ``ValidationFailed`` naming the syntax::

    graph = read_rdf(text)                          # raises ValidationFailed
    serialize(graph, Syntax.TURTLE)                 # "@prefix owl: …"
    local_name(URIRef("https://schema.org/Person")) # "Person"
"""

import json
import re
from enum import StrEnum
from typing import Any

from rdflib import Graph, URIRef
from rdflib.term import Node

from invana.backend.core.errors import ValidationFailed

#: The most text one import reads; schema.org's full JSON-LD is under a fifth of it.
MAX_CHARS = 20_000_000


class Syntax(StrEnum):
    """How RDF is written."""

    TURTLE = "turtle"
    JSON_LD = "json-ld"
    RDF_XML = "rdf-xml"


RDFLIB = {Syntax.TURTLE: "turtle", Syntax.JSON_LD: "json-ld", Syntax.RDF_XML: "xml"}
LABEL = {Syntax.TURTLE: "Turtle", Syntax.JSON_LD: "JSON-LD", Syntax.RDF_XML: "RDF/XML"}
MEDIA = {Syntax.TURTLE: "text/turtle", Syntax.JSON_LD: "application/ld+json", Syntax.RDF_XML: "application/rdf+xml"}
SUFFIX = {Syntax.TURTLE: "ttl", Syntax.JSON_LD: "jsonld", Syntax.RDF_XML: "rdf"}


def detect(text: str) -> Syntax:
    """The syntax ``text`` is written in, from how it starts."""
    head = text.lstrip("﻿ \t\r\n")
    if head[:1] in ("{", "["):
        return Syntax.JSON_LD
    return Syntax.RDF_XML if head.startswith(("<?", "<!", "<rdf:RDF", "<RDF")) else Syntax.TURTLE


def _remote(context: Any) -> bool:
    """Whether a JSON-LD ``@context`` names anything rdflib would fetch: a string, or an ``@import``."""
    if isinstance(context, str):
        return True
    if isinstance(context, list):
        return any(_remote(c) for c in context)
    return isinstance(context, dict) and "@import" in context


def _fetches(node: Any) -> bool:
    """Whether any ``@context`` anywhere in a JSON-LD document, nested ones included, would be fetched."""
    if isinstance(node, list):
        return any(_fetches(n) for n in node)
    if not isinstance(node, dict):
        return False
    if "@context" in node and _remote(node["@context"]):
        return True
    return any(_fetches(v) for v in node.values())


def _refuse_remote_context(text: str) -> None:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValidationFailed(f"That is not JSON-LD: {error.msg} at line {error.lineno}.") from error
    if _fetches(document):
        raise ValidationFailed("The JSON-LD names a remote @context, which Invana does not fetch; inline it.")


def read_rdf(text: str) -> Graph:
    """Parse ``text``; ``ValidationFailed`` when it is empty, too large, remote or not RDF."""
    if not text.strip():
        raise ValidationFailed("The file is empty.")
    if len(text) > MAX_CHARS:
        raise ValidationFailed(f"The file is over {MAX_CHARS:,} characters.")
    syntax = detect(text)
    if syntax is Syntax.JSON_LD:
        _refuse_remote_context(text)
    graph = Graph()
    try:
        graph.parse(data=text, format=RDFLIB[syntax])
    except Exception as error:  # rdflib raises a different class per parser
        raise ValidationFailed(f"That is not {LABEL[syntax]}: {error}") from error
    return graph


def serialize(graph: Graph, syntax: Syntax) -> str:
    """``graph`` written in ``syntax``."""
    return graph.serialize(format=RDFLIB[syntax])


def local_name(iri: Node) -> str:
    """The last segment of ``iri``, after its last ``#`` or ``/``."""
    return re.split(r"[#/]", str(iri).rstrip("#/"))[-1]


def identifier(text: str) -> str:
    """``text`` as an Invana name: letters, digits and ``_``, starting with a letter or ``_``, up to 63."""
    name = re.sub(r"[^A-Za-z0-9_]+", "_", text).strip("_") or "_"
    name = name if re.match(r"[A-Za-z_]", name) else f"_{name}"
    return name[:63]


def is_iri(node: Node) -> bool:
    """Whether ``node`` is an IRI, not a blank node or a literal."""
    return isinstance(node, URIRef)
