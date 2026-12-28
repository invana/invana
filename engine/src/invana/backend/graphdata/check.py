"""The checks a load's rows pass before anything is written, and how each value is read.

Every row is read against the pinned version: its key, then each mapped value
by its property's range, then the property's constraint. One bad row never stops
a load; every refused row comes back with its reasons::

    target = Target.node(airport)
    check_mapping(target, mapping, columns=["iata", "name", "runways"], protocol="cypher")
    checker = Checker(target, mapping)
    for number, row in enumerate(rows, 1):
        checked = checker.check(number, row)          # CheckedRow: key, values, refusals

A source's own repeats (a key, a ``unique`` value) are caught as rows arrive.
What needs the graph is decided where the graph is read, with the helpers at the
end of this module: a ``required`` value missing on a new record, a ``unique``
value another record holds, an edge whose end is no record.

Rows typed by hand (a fix, an add) are read by a ``TypedChecker``: a row carries
only the properties touched, so ``null`` clears a value on a fix, and its
``judge`` refuses what needs the stored record (a fix of no record, a value
changed since it was shown, an add of a key already held)::

    typed = [HandRow(key="BER", values={"runways": 2}, seen={"runways": 1})]
    mapping, rows = typed_rows(target, typed)
    checker = TypedChecker(target, mapping, fix=True, typed=typed)
"""

import json
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field

from invana.backend.graphdata.errors import MappingInvalid, NoKeyColumn, RangeUnsupported
from invana.backend.graphdata.loads import TypeKind
from invana.backend.ontology.models.base import EdgeTypeShape, NodeTypeShape, Property, Range

ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
TRUE, FALSE = {"true", "1", "yes"}, {"false", "0", "no"}
SEPARATOR = "|"  # between the values of a multivalued property in a CSV cell
POINTS_ON = {"cypher"}  # protocols whose databases store a point


class Mapping(BaseModel):
    """Which source column feeds which property."""

    columns: dict[str, str | None] = {}  # column → property name, or null: not loaded
    source: str | None = None  # an edge type: the column holding its source's key
    target: str | None = None  # an edge type: the column holding its target's key
    points: dict[str, Annotated[list[str], Field(min_length=2, max_length=2)]] = {}  # a point → its lat, lon columns

    def read(self) -> set[str]:
        """The columns it reads: those feeding a property, a point's two, an edge type's two ends."""
        used = {column for column, prop in self.columns.items() if prop}
        for pair in self.points.values():
            used.update(pair)
        used.update(end for end in (self.source, self.target) if end)
        return used


class Refusal(BaseModel):
    """Why one row is kept out."""

    row: int
    record_key: str | None  # null when the key itself is missing
    property: str | None  # the property at fault; null for the whole row
    code: str
    message: str
    values: dict[str, Any]  # the row as read


@dataclass(frozen=True)
class Target:
    """What a load writes into: a type's properties, and the key properties that name its records."""

    kind: TypeKind
    name: str
    properties: tuple[Property, ...]
    key: Property | None = None  # a node type's key
    source_key: Property | None = None  # an edge type's source's key
    target_key: Property | None = None  # an edge type's target's key

    @classmethod
    def node(cls, node_type: NodeTypeShape) -> Target:
        key = next(p for p in node_type.properties if p.key)
        return cls(TypeKind.NODE, node_type.name, tuple(node_type.properties), key=key)

    @classmethod
    def edge(cls, edge_type: EdgeTypeShape, source: NodeTypeShape, target: NodeTypeShape) -> Target:
        def key(t: NodeTypeShape) -> Property:
            return next(p for p in t.properties if p.key)

        return cls(
            TypeKind.EDGE, edge_type.name, tuple(edge_type.properties), source_key=key(source), target_key=key(target)
        )

    def property(self, name: str) -> Property | None:
        return next((p for p in self.properties if p.name == name), None)


@dataclass
class CheckedRow:
    """One row read: the record it names, its values by property, and every reason it is refused."""

    row: int
    record_key: str | None
    key: Any = None  # a node's key value
    source: Any = None  # an edge's source key value
    target: Any = None  # an edge's target key value
    values: dict[str, Any] = field(default_factory=dict)  # property → value; a value absent from the row is not here
    refusals: list[Refusal] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.refusals


class ValueRefused(Exception):
    """A value that does not read as its property's range or meet its constraint."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def _quoted(raw: Any) -> str:
    return f"“{raw}”"


def _empty(raw: Any) -> bool:
    return raw is None or (isinstance(raw, str) and not raw.strip()) or raw == []


def _text(p: Property, raw: Any, text: Any) -> str:
    value = str(text).lower() if isinstance(text, bool) else str(raw if isinstance(raw, str) else text)
    if p.range is Range.ENUM and value not in p.values:
        raise ValueRefused("value.enum", f"{p.name} is {_quoted(value)}, not one of {', '.join(p.values)}")
    return value


def _int(p: Property, raw: Any, text: Any) -> int:
    number = _number(text)
    if number is None or not float(number).is_integer():
        raise ValueRefused("value.range", f"{p.name} is {_quoted(raw)}, not a whole number")
    return int(number)


def _float(p: Property, raw: Any, text: Any) -> float:
    number = _number(text)
    if number is None:
        raise ValueRefused("value.range", f"{p.name} is {_quoted(raw)}, not a number")
    return float(number)


def _bool(p: Property, raw: Any, text: Any) -> bool:
    if isinstance(text, bool):
        return text
    if str(text).lower() in TRUE | FALSE:
        return str(text).lower() in TRUE
    raise ValueRefused("value.range", f"{p.name} is {_quoted(raw)}, not true or false")


def _date(p: Property, raw: Any, text: Any) -> str:
    try:
        if isinstance(text, str) and ISO_DATE.fullmatch(text):
            return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    raise ValueRefused("value.range", f"{p.name} is {_quoted(raw)}, not a date (YYYY-MM-DD)")


def _datetime(p: Property, raw: Any, text: Any) -> str:
    try:
        moment = datetime.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        moment = None
    if moment is None:
        raise ValueRefused("value.range", f"{p.name} is {_quoted(raw)}, not a date and time (ISO 8601)")
    return (moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)).isoformat()


READERS = {
    Range.STRING: _text,
    Range.ENUM: _text,
    Range.INT: _int,
    Range.FLOAT: _float,
    Range.MONEY: _float,
    Range.BOOL: _bool,
    Range.DATE: _date,
    Range.DATETIME: _datetime,
    Range.POINT: lambda p, raw, _: _point(p, raw),
}


def _one(p: Property, raw: Any) -> Any:
    """One value of ``p``'s range, or ``ValueRefused``."""
    if isinstance(raw, dict | list) and p.range is not Range.POINT:
        raise ValueRefused("value.range", f"{p.name} is {_quoted(json.dumps(raw))}, not a single value")
    return READERS[p.range](p, raw, raw.strip() if isinstance(raw, str) else raw)


def _number(raw: Any) -> int | float | None:
    """A number from a JSON number or text; ``None`` for anything else, a boolean, NaN or infinity."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int | float):
        return raw if math.isfinite(raw) else None
    if isinstance(raw, str):
        try:
            return int(raw)
        except ValueError:
            pass
        try:
            number = float(raw)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def read_place(lat: Any, lon: Any) -> tuple[float, float] | None:
    """The place ``lat`` and ``lon`` name, in degrees; ``None`` when either is not a number or is out of range."""
    north, east = _number(lat), _number(lon)
    if north is None or east is None or not -90 <= north <= 90 or not -180 <= east <= 180:
        return None
    return float(north), float(east)


def _point(p: Property, raw: Any) -> dict[str, float]:
    """A point from ``"lat, lon"``, ``[lat, lon]`` or ``{"lat", "lon"}``."""
    parts: list[Any] | None = None
    if isinstance(raw, str):
        parts = [s.strip() for s in raw.split(",")]
    elif isinstance(raw, list | tuple):
        parts = list(raw)
    elif isinstance(raw, dict):
        parts = [raw.get("lat", raw.get("latitude")), raw.get("lon", raw.get("longitude"))]
    place = read_place(*parts) if parts and len(parts) == 2 else None
    if place is None:
        raise ValueRefused("value.range", f"{p.name} is {_quoted(raw)}, not a point (lat, lon)")
    return {"lat": place[0], "lon": place[1]}


def _constrained(p: Property, value: Any) -> None:
    """Refuse a value outside ``p``'s constraint: a bound compared as stored, or a list of allowed values."""
    rule = p.constraint
    if rule is None:
        return
    if rule.values is not None and str(value) not in rule.values:
        raise ValueRefused("value.enum", f"{p.name} is {_quoted(value)}, not one of {', '.join(rule.values)}")
    for bound, code, word, below in ((rule.min, "value.min", "below", True), (rule.max, "value.max", "above", False)):
        if bound is None:
            continue
        comparable = (isinstance(bound, int | float) and isinstance(value, int | float)) or (
            isinstance(bound, str) and isinstance(value, str)
        )
        if comparable and ((value < bound) if below else (value > bound)):
            raise ValueRefused(code, f"{p.name} is {_quoted(value)}, {word} {bound}")


def read_value(p: Property, raw: Any) -> Any:
    """``raw`` read as ``p``'s value: ``None`` for no value, a list when multivalued; or ``ValueRefused``."""
    if _empty(raw):
        return None
    if p.multivalued:
        items = raw if isinstance(raw, list) else [part.strip() for part in str(raw).split(SEPARATOR)]
        values = [_one(p, item) for item in items if not _empty(item)]
        for value in values:
            _constrained(p, value)
        return values or None
    value = _one(p, raw)
    _constrained(p, value)
    return value


def check_mapping(target: Target, mapping: Mapping, columns: list[str], protocol: str) -> None:
    """Refuse a mapping the load cannot run: an unknown column or property, a property twice, or no key column."""
    held = set(columns)
    named = [c for c in [*mapping.columns, mapping.source, mapping.target] if c is not None]
    named += [c for pair in mapping.points.values() for c in pair]
    missing = sorted({c for c in named if c not in held})
    if missing:
        raise MappingInvalid(f"The source has no column {', '.join(missing)}.")
    fed = [p for p in mapping.columns.values() if p is not None] + list(mapping.points)
    unknown = sorted({p for p in fed if target.property(p) is None})
    if unknown:
        raise MappingInvalid(f"{target.name} declares no property {', '.join(unknown)}.")
    twice = sorted({p for p in fed if fed.count(p) > 1})
    if twice:
        raise MappingInvalid(f"More than one column feeds {', '.join(twice)}.")
    ranges = {p: prop.range for p in fed if (prop := target.property(p)) is not None}
    not_points = sorted(p for p in mapping.points if ranges[p] is not Range.POINT)
    if not_points:
        raise MappingInvalid(f"Only a point takes a lat and a lon column; {', '.join(not_points)} is not one.")
    if target.kind is TypeKind.NODE and target.key is not None and target.key.name not in fed:
        raise NoKeyColumn(f"No column is mapped to {target.key.name}, the key of {target.name}.")
    if target.kind is TypeKind.EDGE and (mapping.source is None or mapping.target is None):
        raise NoKeyColumn(f"{target.name} needs a column for each end: the source's key and the target's key.")
    points = sorted(p for p in set(fed) if ranges[p] is Range.POINT)
    if points and protocol not in POINTS_ON:
        raise RangeUnsupported(f"This database stores no point, so {', '.join(points)} cannot be loaded.")


def unique_key(value: Any) -> str:
    """How a value is compared for uniqueness, and how ``check_held``'s holders are keyed."""
    return json.dumps(value, sort_keys=True)


class Checker:
    """Checks one source's rows in order, remembering its keys and ``unique`` values to catch repeats."""

    def __init__(self, target: Target, mapping: Mapping) -> None:
        self.target, self.mapping = target, mapping
        self._keys: dict[str, int] = {}  # record key → the row it was first on
        self._unique: dict[tuple[str, str], int] = {}  # (property, value) → the row it was first on

    def check(self, number: int, row: dict[str, Any]) -> CheckedRow:
        """Read ``row``, the ``number``-th of the source, and every reason to refuse it."""
        checked = CheckedRow(row=number, record_key=None)

        def refuse(code: str, message: str, prop: str | None = None) -> None:
            checked.refusals.append(
                Refusal(
                    row=number, record_key=checked.record_key, property=prop, code=code, message=message, values=row
                )
            )

        self._key(checked, row, refuse)
        for column, name in self.mapping.columns.items():
            if name is None:
                continue
            prop = self.target.property(name)
            assert prop is not None  # check_mapping refused anything else
            try:
                value = read_value(prop, row.get(column))
            except ValueRefused as refused:
                refuse(refused.code, refused.message, name)
                continue
            if value is not None:
                checked.values[name] = value
        for name, (lat, lon) in self.mapping.points.items():
            prop = self.target.property(name)
            assert prop is not None
            if _empty(row.get(lat)) and _empty(row.get(lon)):
                continue
            try:
                checked.values[name] = read_value(prop, [row.get(lat), row.get(lon)])
            except ValueRefused as refused:
                refuse(refused.code, refused.message, name)
        if self.target.kind is TypeKind.NODE and self.target.key is not None and checked.key is not None:
            checked.values[self.target.key.name] = checked.key
        if checked.record_key is not None:
            self._repeats(checked, refuse)
        return checked

    def _key(self, checked: CheckedRow, row: dict[str, Any], refuse: Any) -> None:
        """The record the row names: a node's key, or an edge's two ends."""
        if self.target.kind is TypeKind.NODE:
            key = self.target.key
            assert key is not None
            column = next(c for c, p in self.mapping.columns.items() if p == key.name)
            value = self._key_value(key, row.get(column), refuse)
            if value is not None:
                checked.key, checked.record_key = value, str(value)
            return
        assert self.target.source_key is not None and self.target.target_key is not None
        assert self.mapping.source is not None and self.mapping.target is not None
        source = self._key_value(self.target.source_key, row.get(self.mapping.source), refuse, end="from")
        target = self._key_value(self.target.target_key, row.get(self.mapping.target), refuse, end="to")
        if source is not None and target is not None:
            checked.source, checked.target, checked.record_key = source, target, f"{source}→{target}"

    def _key_value(self, key: Property, raw: Any, refuse: Any, end: str | None = None) -> Any:
        where = f"{end}, {key.name}," if end else key.name
        if _empty(raw):
            refuse("row.no_key", f"{where} is empty, and it names the record", key.name)
            return None
        try:
            return _one(key, raw)
        except ValueRefused as refused:
            refuse(refused.code, refused.message, key.name)
            return None

    def judge(self, checked: CheckedRow, stored: dict[str, Any] | None) -> list[Refusal]:
        """Reasons to refuse a row that need the record the graph holds for it (``None``: none); none here."""
        return []

    def _repeats(self, checked: CheckedRow, refuse: Any) -> None:
        """A key, or a ``unique`` value, an earlier row of this source already had."""
        assert checked.record_key is not None
        first = self._keys.setdefault(checked.record_key, checked.row)
        if first != checked.row:
            refuse("row.repeated_key", f"{checked.record_key} is on row {first} already")
        for prop in self.target.properties:
            if not prop.unique or prop.key or checked.values.get(prop.name) is None:
                continue
            seen = (prop.name, unique_key(checked.values[prop.name]))
            first = self._unique.setdefault(seen, checked.row)
            if first != checked.row:
                refuse(
                    "value.unique",
                    f"{prop.name} {_quoted(checked.values[prop.name])} is on row {first} already",
                    prop.name,
                )


def _refusal(checked: CheckedRow, code: str, message: str, prop: str | None, values: dict[str, Any]) -> Refusal:
    return Refusal(
        row=checked.row, record_key=checked.record_key, property=prop, code=code, message=message, values=values
    )


def check_new(target: Target, checked: CheckedRow, row: dict[str, Any]) -> list[Refusal]:
    """For a row that creates a record: every ``required`` property it leaves empty."""
    return [
        _refusal(checked, "value.required", f"{p.name} is empty, and a new {target.name} needs it", p.name, row)
        for p in target.properties
        if p.required and not p.key and checked.values.get(p.name) is None
    ]


def check_held(checked: CheckedRow, holders: dict[str, dict[str, str]], row: dict[str, Any]) -> list[Refusal]:
    """Every ``unique`` value of the row that another record holds: ``holders`` is property → value → record key."""
    found = []
    for name, held in holders.items():
        value = checked.values.get(name)
        holder = held.get(unique_key(value)) if value is not None else None
        if holder is not None and holder != checked.record_key:
            found.append(_refusal(checked, "value.unique", f"{name} {_quoted(value)} is held by {holder}", name, row))
    return found


def check_ends(
    target: Target, checked: CheckedRow, source_held: bool, target_held: bool, row: dict[str, Any]
) -> list[Refusal]:
    """An edge row whose end is no record, with both ends named."""
    if source_held and target_held:
        return []
    missing = [
        f"from {checked.source}" if not source_held else None,
        f"to {checked.target}" if not target_held else None,
    ]
    named = " and ".join(m for m in missing if m)
    message = f"{named} names no record; {target.name} joins {checked.source} to {checked.target}"
    return [_refusal(checked, "edge.no_endpoint", message, None, row)]


def check_single(target: Target, checked: CheckedRow, held: int, row: dict[str, Any]) -> list[Refusal]:
    """An edge row whose two ends several edges of the type join already: which one it is cannot be told."""
    if held < 2:
        return []
    message = f"{held} {target.name} edges join {checked.source} to {checked.target}; the row cannot say which it is"
    return [_refusal(checked, "edge.several", message, None, row)]


# ── rows typed by hand ──


class HandRow(BaseModel):
    """One record typed by hand: its key, the values touched (``null`` clears on a fix), the values shown."""

    key: Any
    values: dict[str, Any] = {}  # property name → value; a property not here keeps its value
    seen: dict[str, Any] = {}  # property name → the value shown when it was typed; a fix compares it


def typed_rows(target: Target, typed: list[HandRow]) -> tuple[Mapping, list[dict[str, Any]]]:
    """A mapping of every property touched (the key first) onto itself, and the rows to read through it."""
    key = target.key
    assert key is not None
    touched = dict.fromkeys([key.name, *(name for row in typed for name in row.values)])
    return Mapping(columns={name: name for name in touched}), [{**row.values, key.name: row.key} for row in typed]


class TypedChecker(Checker):
    """Checks rows typed by hand: a fix updates records that exist, an add creates new ones."""

    def __init__(self, target: Target, mapping: Mapping, *, fix: bool, typed: list[HandRow]) -> None:
        super().__init__(target, mapping)
        self.fix, self.typed = fix, typed

    def check(self, number: int, row: dict[str, Any]) -> CheckedRow:
        """As ``Checker.check``; then a key changed is refused, and on a fix an emptied value is cleared."""
        checked = super().check(number, row)
        typed, key = self.typed[number - 1], self.target.key
        assert key is not None
        if key.name in typed.values and checked.key is not None and _differs(key, typed.values[key.name], checked.key):
            checked.refusals.append(
                _refusal(checked, "row.key_fixed", f"{key.name}, the key, stays {checked.key}", key.name, row)
            )
        if not self.fix:
            return checked
        faulted = {r.property for r in checked.refusals}
        for name in typed.values:
            prop = self.target.property(name)
            if prop is None or name in checked.values or name in faulted:
                continue
            if prop.required:
                message = f"{name} is required, so it cannot be cleared"
                checked.refusals.append(_refusal(checked, "value.required", message, name, row))
            else:
                checked.values[name] = None  # cleared
        return checked

    def judge(self, checked: CheckedRow, stored: dict[str, Any] | None) -> list[Refusal]:
        """A fix of no record, or of a value changed since it was shown; an add of a key already held."""
        key = self.target.key
        assert key is not None
        row = {**self.typed[checked.row - 1].values, key.name: checked.key}  # the row as read
        if not self.fix:
            message = f"{checked.record_key} is held by a record already"
            return [] if stored is None else [_refusal(checked, "row.key_held", message, None, row)]
        if stored is None:
            return [_refusal(checked, "row.no_record", f"No record has the key {checked.record_key}", None, row)]
        found = []
        for name, shown in self.typed[checked.row - 1].seen.items():
            prop = self.target.property(name)
            if prop is not None and _differs(prop, shown, stored.get(prop.db_key)):
                message = f"{name} changed since it was shown as {_quoted(shown)}"
                found.append(_refusal(checked, "value.changed_since", message, name, row))
        return found


def _differs(prop: Property, raw: Any, stored: Any) -> bool:
    """Whether ``raw``, read as ``prop``'s value, is not ``stored``; one that does not read differs."""
    try:
        return read_value(prop, raw) != stored
    except ValueRefused:
        return True
