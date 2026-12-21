"""A model version as LinkML YAML, and back.

LinkML is the exchange format, never the store. A node type is a class; an edge
type is a class with ``represents_relationship: true`` whose ``subject`` and
``object`` slots name its ends. A type's or property's ``iri`` is its
``class_uri`` or ``slot_uri``; a parent is ``is_a`` and an abstract type
``abstract``. What LinkML has no word for (the label, the
property key, index, a status other than ``approved``, tags) rides in
``annotations`` under ``invana_*``, so an export imports back to the same types::

    text = to_linkml("AirRoutes", "Airports and routes", content)
    draft = from_linkml(text)          # a ModelDraft, ends by node type name
"""

from typing import Any

import yaml
from pydantic import ValidationError as PydanticValidationError

from invana.backend.core.errors import ValidationFailed
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Geo, NodeTypeShape, Property, Range, Status
from invana.backend.ontology.models.store import EdgeTypeIn, ModelDraft, NodeTypeIn, check_model_name

TO_LINKML = {
    Range.STRING: "string",
    Range.INT: "integer",
    Range.FLOAT: "float",
    Range.BOOL: "boolean",
    Range.DATE: "date",
    Range.DATETIME: "datetime",
    Range.MONEY: "decimal",
}
FROM_LINKML = {v: k for k, v in TO_LINKML.items()}
ENDS = ("subject", "object")


def _range(p: Property, enums: dict[str, Any], owner: str) -> tuple[str, dict[str, Any]]:
    """The LinkML range, and the annotation a range LinkML lacks needs."""
    if p.range is Range.ENUM:
        enum_name = f"{owner}_{p.name}_enum"
        enums[enum_name] = {"permissible_values": {v: {} for v in p.values}}
        return enum_name, {}
    if p.range is Range.POINT:
        return "string", {"invana_range": "point"}
    return TO_LINKML[p.range], {}


def _standing(item: Property | NodeTypeShape | EdgeTypeShape) -> dict[str, Any]:
    """Status and tags as annotations, only when they are not the default."""
    found: dict[str, Any] = {"invana_status": item.status.value} if item.status is not Status.APPROVED else {}
    return found | ({"invana_tags": list(item.tags)} if item.tags else {})


def _read_standing(annotations: dict[str, Any]) -> dict[str, Any]:
    """``invana_status`` and ``invana_tags``, as a type's or property's fields."""
    return {"status": annotations.get("invana_status", "approved"), "tags": annotations.get("invana_tags") or []}


def _invana_annotations(p: Property) -> dict[str, Any]:
    """What LinkML has no word for."""
    found = {
        "invana_property": p.property if p.property and p.property != p.name else None,
        "invana_unique": True if p.unique else None,
        "invana_index": p.index.value if p.index.value != "none" else None,
        "invana_allowed": list(p.constraint.values) if p.constraint and p.constraint.values else None,
    }
    return {k: v for k, v in found.items() if v is not None} | _standing(p)


def _slot(p: Property, enums: dict[str, Any], owner: str) -> dict[str, Any]:
    range_, annotations = _range(p, enums, owner)
    slot: dict[str, Any] = {"range": range_}
    if p.iri:
        slot["slot_uri"] = p.iri
    flags = {"identifier": p.key, "required": p.required, "multivalued": p.multivalued}
    slot |= {k: True for k, on in flags.items() if on}
    if p.description:
        slot["description"] = p.description
    if p.constraint is not None:
        bounds = {"minimum_value": p.constraint.min, "maximum_value": p.constraint.max}
        slot |= {k: v for k, v in bounds.items() if v is not None}
    annotations |= _invana_annotations(p)
    if annotations:
        slot["annotations"] = annotations
    return slot


def to_linkml(name: str, description: str, content: Content) -> str:
    """``content`` as a LinkML schema named ``name``."""
    enums: dict[str, Any] = {}
    classes: dict[str, Any] = {}
    for t in content.node_types:
        cls: dict[str, Any] = {"class_uri": t.iri} if t.iri else {}
        parent = content.node_type(t.extends) if t.extends else None
        if parent is not None:
            cls["is_a"] = parent.name
        if t.abstract:
            cls["abstract"] = True
        if t.description:
            cls["description"] = t.description
        annotations = {"invana_label": t.label} if t.label and t.label != t.name else {}
        if t.geo is not None:
            annotations["invana_geo"] = f"{t.geo.lat},{t.geo.lon}"
        annotations |= _standing(t)
        if annotations:
            cls["annotations"] = annotations
        cls["attributes"] = {p.name: _slot(p, enums, t.name) for p in t.properties}
        classes[t.name] = cls
    for e in content.edge_types:
        source, target = content.node_type(e.source_key), content.node_type(e.target_key)
        cls = {"represents_relationship": True}
        if e.iri:
            cls["class_uri"] = e.iri
        if e.description:
            cls["description"] = e.description
        edge_annotations = ({"invana_type": e.type} if e.type and e.type != e.name else {}) | _standing(e)
        if edge_annotations:
            cls["annotations"] = edge_annotations
        cls["attributes"] = {
            "subject": {"range": source.name if source else None, "required": True},
            "object": {"range": target.name if target else None, "required": True},
            **{p.name: _slot(p, enums, e.name) for p in e.properties},
        }
        classes[e.name] = cls
    schema: dict[str, Any] = {
        "id": f"https://invana.io/models/{name}",
        "name": name,
        "description": description,
        "prefixes": {"linkml": "https://w3id.org/linkml/"},
        "imports": ["linkml:types"],
        "default_range": "string",
        "classes": classes,
    }
    if enums:
        schema["enums"] = enums
    return yaml.safe_dump(schema, sort_keys=False, allow_unicode=True)


def type_as_linkml(name: str, description: str, content: Content, type_name: str) -> str | None:
    """One node or edge type of ``content`` as LinkML: its class and the enums its slots use; ``None`` when there is
    no type ``type_name``."""
    schema = yaml.safe_load(to_linkml(name, description, content))
    cls = schema["classes"].get(type_name)
    if cls is None:
        return None
    used = {slot.get("range") for slot in (cls.get("attributes") or {}).values() if isinstance(slot, dict)}
    schema["classes"] = {type_name: cls}
    enums = {k: v for k, v in (schema.get("enums") or {}).items() if k in used}
    schema.pop("enums", None)
    if enums:
        schema["enums"] = enums
    return yaml.safe_dump(schema, sort_keys=False, allow_unicode=True)


def _geo(value: Any) -> Geo | None:
    """``invana_geo`` (``lat,lon``) as a ``Geo``; anything else is none."""
    if not isinstance(value, str) or value.count(",") != 1:
        return None
    lat, lon = (part.strip() for part in value.split(","))
    return Geo(lat=lat or None, lon=lon or None)


def _property(name: str, slot: dict[str, Any], enums: dict[str, Any]) -> Property:
    annotations = slot.get("annotations") or {}
    raw = slot.get("range") or "string"
    values: list[str] = []
    if annotations.get("invana_range") == "point":
        range_ = Range.POINT
    elif raw in enums:
        range_ = Range.ENUM
        values = list((enums[raw] or {}).get("permissible_values") or {})
    elif raw in FROM_LINKML:
        range_ = FROM_LINKML[raw]
    else:
        raise ValidationFailed(f"{name} has range {raw!r}, which Invana does not map.")
    constraint = None
    if any(k in slot for k in ("minimum_value", "maximum_value")) or annotations.get("invana_allowed"):
        constraint = {
            "min": slot.get("minimum_value"),
            "max": slot.get("maximum_value"),
            "values": annotations.get("invana_allowed"),
        }
    return Property.model_validate(
        {
            "name": name,
            "property": annotations.get("invana_property"),
            "range": range_,
            "values": values,
            "key": bool(slot.get("identifier")),
            "required": bool(slot.get("required")),
            "unique": bool(annotations.get("invana_unique")),
            "multivalued": bool(slot.get("multivalued")),
            "index": annotations.get("invana_index", "none"),
            "constraint": constraint,
            "description": slot.get("description") or "",
            "iri": slot.get("slot_uri"),
            **_read_standing(annotations),
        }
    )


def from_linkml(text: str) -> ModelDraft:
    """A LinkML schema as a model draft; a class that represents a relationship becomes an edge type."""
    try:
        return _from_linkml(text)
    except PydanticValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise ValidationFailed(f"The schema does not fit a model at {where}: {first['msg']}.") from error


def _from_linkml(text: str) -> ModelDraft:
    try:
        schema = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ValidationFailed(f"That is not YAML: {error}") from error
    if not isinstance(schema, dict) or not schema.get("name"):
        raise ValidationFailed("A LinkML schema needs a name.")
    check_model_name(schema["name"])
    enums = schema.get("enums") or {}
    node_types: list[NodeTypeIn] = []
    edge_types: list[EdgeTypeIn] = []
    for class_name, raw in (schema.get("classes") or {}).items():
        cls = raw or {}
        annotations = cls.get("annotations") or {}
        attributes = cls.get("attributes") or {}
        if cls.get("represents_relationship"):
            ends = {end: (attributes.get(end) or {}).get("range") for end in ENDS}
            if not all(ends.values()):
                raise ValidationFailed(f"{class_name} represents a relationship but names no subject or object.")
            edge_types.append(
                EdgeTypeIn(
                    name=class_name,
                    type=annotations.get("invana_type"),
                    source=ends["subject"],
                    target=ends["object"],
                    description=cls.get("description") or "",
                    iri=cls.get("class_uri"),
                    **_read_standing(annotations),
                    properties=[_property(n, s or {}, enums) for n, s in attributes.items() if n not in ENDS],
                )
            )
        else:
            node_types.append(
                NodeTypeIn(
                    name=class_name,
                    label=annotations.get("invana_label"),
                    description=cls.get("description") or "",
                    iri=cls.get("class_uri"),
                    extends=cls.get("is_a"),
                    abstract=bool(cls.get("abstract")),
                    geo=_geo(annotations.get("invana_geo")),
                    **_read_standing(annotations),
                    properties=[_property(n, s or {}, enums) for n, s in attributes.items()],
                )
            )
    return ModelDraft(
        name=schema["name"],
        description=schema.get("description") or "",
        node_types=node_types,
        edge_types=edge_types,
    )
