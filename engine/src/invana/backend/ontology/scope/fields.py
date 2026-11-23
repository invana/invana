"""A World's time and geo fields: which property of each type its window, box and regions read.

A World picks them per seen node or edge type, so one type may be filtered on
``opened`` in one World and ``inspected`` in another. The engine checks every
pick against the active versions and the guardrails, and suggests candidates by
range and name; nothing is set until someone picks it::

    rows = check_fields(fields, seen, guards)       # raises WorldInvalid with the reason
    offer = field_candidates(models)                 # per type: the properties each field may take
"""

import uuid
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import Enum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base
from invana.backend.ontology.errors import WorldInvalid
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape, Property, Range
from invana.backend.ontology.scope.guardrails import Guarded, GuardrailRule


class FieldKind(StrEnum):
    """What a World's filter reads a property as."""

    TIME = "time"  # an event or a reading: inside the window
    TIME_START = "time_start"  # a period's start: on or before the window's end
    TIME_END = "time_end"  # a period's end: on or after the window's start
    LAT = "lat"
    LON = "lon"
    REGION = "region"


FIELD_RANGES = {
    FieldKind.TIME: {Range.DATE, Range.DATETIME},
    FieldKind.TIME_START: {Range.DATE, Range.DATETIME},
    FieldKind.TIME_END: {Range.DATE, Range.DATETIME},
    FieldKind.LAT: {Range.FLOAT, Range.INT},
    FieldKind.LON: {Range.FLOAT, Range.INT},
    FieldKind.REGION: {Range.STRING, Range.ENUM},
}
LIKELY = {  # names a pick is suggested from, best first
    FieldKind.TIME: ("timestamp", "time", "at", "date", "created_at", "occurred_at"),
    FieldKind.TIME_START: ("valid_from", "start", "starts_at", "from", "opened"),
    FieldKind.TIME_END: ("valid_to", "end", "ends_at", "to", "closed"),
    FieldKind.LAT: ("lat", "latitude"),
    FieldKind.LON: ("lon", "lng", "long", "longitude"),
    FieldKind.REGION: ("region", "country", "country_code", "iso_country"),
}
PAIRS = ((FieldKind.TIME_START, FieldKind.TIME_END), (FieldKind.LAT, FieldKind.LON))


class WorldField(Base):
    """Which property one type's filter reads in one World."""

    __tablename__ = "world_type_fields"

    world_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), primary_key=True)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), primary_key=True)
    type_key: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    field: Mapped[FieldKind] = mapped_column(
        Enum(FieldKind, name="world_field_kind", values_callable=lambda e: [m.value for m in e]), primary_key=True
    )
    property: Mapped[str]  # the property's model name


class FieldIn(BaseModel):
    """A field to set: a type (``model`` and ``type`` names), which field, and the property it reads."""

    model: str
    type: str
    field: FieldKind
    property: str


class FieldOut(FieldIn):
    """A field as set, and whether its property is still on the type's active version."""

    kind: Literal["node", "edge"]
    ok: bool


class Candidates(BaseModel):
    """What each field of one type may read, and the suggested pick."""

    model: str
    type: str
    kind: Literal["node", "edge"]
    options: dict[FieldKind, list[str]]
    suggested: dict[FieldKind, str]


TypeShape = NodeTypeShape | EdgeTypeShape


def _types(content: Content) -> list[tuple[Literal["node", "edge"], TypeShape]]:
    return [("node", t) for t in content.node_types] + [("edge", e) for e in content.edge_types]


def _fits(field: FieldKind, prop: Property) -> bool:
    return prop.range in FIELD_RANGES[field] and not prop.multivalued


def check_fields(
    fields: list[FieldIn],
    seen: dict[str, tuple[Model, Content]],
    hidden: set[tuple[uuid.UUID, uuid.UUID]],
    guards: Guarded,
) -> list[WorldField]:
    """Rows for ``fields``, or ``WorldInvalid`` naming the first that does not fit.

    ``seen`` is the World's models by name with their active content; ``hidden`` its hidden (model, type key) pairs.
    """
    rows: dict[tuple[uuid.UUID, uuid.UUID, FieldKind], WorldField] = {}
    picked: dict[tuple[uuid.UUID, uuid.UUID], set[FieldKind]] = {}
    for f in fields:
        where = f"{f.model}.{f.type}"
        if f.model not in seen:
            raise WorldInvalid(f"The World sets a field on {where}, but it does not see {f.model}.")
        model, content = seen[f.model]
        shape = next((t for _, t in _types(content) if t.name == f.type), None)
        if shape is None:
            raise WorldInvalid(f"{f.model}'s active version has no node or edge type named {f.type!r}.")
        if (model.id, shape.key) in hidden:
            raise WorldInvalid(f"The World hides {where}, so it cannot filter it.")
        prop = next((p for p in shape.properties if p.name == f.property), None)
        if prop is None:
            raise WorldInvalid(f"{where} has no property {f.property!r}.")
        if not _fits(f.field, prop):
            ranges = " or ".join(sorted(r.value for r in FIELD_RANGES[f.field]))
            raise WorldInvalid(f"{where}.{prop.name} cannot be its {f.field} field: that takes one {ranges} value.")
        if guards.rule(where, prop.name) is GuardrailRule.NEVER_LEAVES:
            raise WorldInvalid(f"{where}.{prop.name} never leaves this Graph, so a World cannot filter on it.")
        key = (model.id, shape.key, f.field)
        if key in rows:
            raise WorldInvalid(f"{where} has two {f.field} fields; pick one.")
        rows[key] = WorldField(model_id=model.id, type_key=shape.key, field=f.field, property=prop.name)
        picked.setdefault((model.id, shape.key), set()).add(f.field)
    for (model_id, key), kinds in picked.items():
        name = next(
            f"{m.name}.{t.name}" for m, c in seen.values() for _, t in _types(c) if m.id == model_id and t.key == key
        )
        if FieldKind.TIME in kinds and kinds & {FieldKind.TIME_START, FieldKind.TIME_END}:
            raise WorldInvalid(f"{name} has a time field and a period; pick one.")
        for a, b in PAIRS:
            if (a in kinds) != (b in kinds):
                raise WorldInvalid(f"{name} needs both {a} and {b}, or neither.")
    return list(rows.values())


def _suggest(field: FieldKind, options: list[str]) -> str | None:
    for name in LIKELY[field]:
        if name in options:
            return name
    return options[0] if field in (FieldKind.TIME, FieldKind.REGION) and len(options) == 1 else None


def field_candidates(models: list[tuple[Model, Content]]) -> list[Candidates]:
    """Per node and edge type of ``models``: the properties each field may take, and a likely pick."""
    found = []
    for model, content in models:
        for kind, shape in _types(content):
            options = {f: [p.name for p in shape.properties if _fits(f, p)] for f in FieldKind}
            suggested = {f: s for f in FieldKind if (s := _suggest(f, options[f])) is not None}
            if any(options.values()):
                found.append(
                    Candidates(model=model.name, type=shape.name, kind=kind, options=options, suggested=suggested)
                )
    return found
