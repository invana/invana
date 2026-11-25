"""Starters: models that ship with Invana, as LinkML files beside this module.

A starter is copied into a Graph as a new model whose v1 is a draft, so it can
be edited before it is published::

    starters()                 # [Starter(name="airroutes", title="AirRoutes", ...)]
    draft = load_starter("airroutes")
"""

from importlib.resources import files

import yaml
from pydantic import BaseModel

from invana.backend.core.errors import NotFound
from invana.backend.ontology.exchange.linkml import from_linkml
from invana.backend.ontology.models.store import ModelDraft


class Starter(BaseModel):
    """A starter, as listed."""

    name: str  # the file's stem
    title: str  # the model name it creates
    description: str


def _files() -> dict[str, str]:
    folder = files(__package__)
    return {f.name.removesuffix(".yaml"): f.read_text() for f in folder.iterdir() if f.name.endswith(".yaml")}


def starters() -> list[Starter]:
    """Every starter, by name."""
    listed = []
    for name, text in sorted(_files().items()):
        schema = yaml.safe_load(text)
        listed.append(Starter(name=name, title=schema["name"], description=schema.get("description") or ""))
    return listed


def load_starter(name: str) -> ModelDraft:
    """The starter ``name`` as a model draft, or ``NotFound``."""
    text = _files().get(name)
    if text is None:
        raise NotFound(f"No starter named {name!r}.")
    return from_linkml(text)
