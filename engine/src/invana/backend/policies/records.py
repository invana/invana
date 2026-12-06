"""Which records, on a policy's Models tab before it is saved: how many records a type's filters keep, and one record
as a tool call would carry it under the tabs being edited.

Both read the Graph through the person's own connection, in its default World, and count in the database::

    out = await count_matching(acting, CountIn(graph="case-files", type="CaseFiles.Case", where=[sealed]))
    out.matched, out.total          # 1902, 1940

    shown = await preview(acting, PreviewIn(tabs=tabs, graph="case-files", type="CaseFiles.Person"))
    shown.fields[0].value           # "PERSON_NAME_1": Masked, shown as the stand-in it would be sent as, never minted
"""

import uuid
from typing import Any

from pydantic import BaseModel

from invana.backend.graphdata.records import list_records
from invana.backend.graphdata.run import Acting
from invana.backend.graphs.graphs import Graph, get_graph
from invana.backend.ontology.models.base import NodeTypeShape
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.queryplan.ir import Filter
from invana.backend.ontology.scope.guardrails import guarded
from invana.backend.policies.compiled import Policy, graph_view, people_level
from invana.backend.policies.errors import PolicyInvalid
from invana.backend.policies.gateway import stand_in_kind
from invana.backend.policies.models import LEVELS, Level
from invana.backend.policies.overview import policy_from
from invana.backend.policies.store import PolicyIn, node_type, where_problem


class CountIn(BaseModel):
    """A type's Which records filters, before they are saved."""

    graph: str
    type: str  # Model.Type
    where: list[Filter] = []


class Matched(BaseModel):
    """How many of a type's records the filters keep, of all it holds."""

    matched: int
    total: int


class PreviewIn(BaseModel):
    """The tabs being edited, and the type to show one record of."""

    tabs: PolicyIn
    graph: str
    type: str  # Model.Type


class PreviewField(BaseModel):
    """One property of the record, at the level the tabs give it."""

    field: str
    range: str
    level: Level
    value: Any | None  # the value when Readable, the stand-in when Masked, null otherwise


class Preview(BaseModel):
    """The first record inside the tabs' Which records, as a tool call would carry it; key null when none matches."""

    key: Any | None
    fields: list[PreviewField]


async def _type(acting: Acting, graph_name: str, type_name: str) -> tuple[Graph, NodeTypeShape]:
    graph = await get_graph(acting.session, graph_name, acting.principal.user_id)
    shape = node_type(await actives(acting.session, graph), type_name)
    if shape is None:
        raise PolicyInvalid(f"{type_name} is not a node type of {graph_name}'s published models.")
    return graph, shape


async def count_matching(acting: Acting, body: CountIn) -> Matched:
    """How many of ``body.type``'s records ``body.where`` keeps, of all it holds, counted in the database."""
    graph, shape = await _type(acting, body.graph, body.type)
    if (problem := where_problem(body.type, shape, body.where)) is not None:
        raise PolicyInvalid(problem)
    model, _, name = body.type.partition(".")
    total = (await list_records(acting, graph, model=model, type=name, limit=1)).total
    if not body.where:
        return Matched(matched=total, total=total)
    matched = (await list_records(acting, graph, model=model, type=name, limit=1, within=body.where)).total
    return Matched(matched=matched, total=total)


async def preview(acting: Acting, body: PreviewIn) -> Preview:
    """The first record, in key order, inside the tabs' Which records for ``body.type``, at the levels the tabs give
    under the people ceiling; the cap is not applied. A Masked value is shown as its stand-in, never minted."""
    graph, shape = await _type(acting, body.graph, body.type)
    base = Policy(
        id=uuid.uuid4(),
        name=body.tabs.name,
        version=0,
        builtin=False,
        models=(),
        fields=(),
        records=(),
        paths={},
        tools={},
    )
    policy = await policy_from(acting.session, acting.principal, base, body.tabs)
    models = await actives(acting.session, graph)
    view = graph_view(policy, graph.id, models)
    people = await guarded(acting.session, graph)
    within = [Filter(**f) for f in view.records.get(body.type, [])] or None
    model, _, name = body.type.partition(".")
    page = await list_records(acting, graph, model=model, type=name, limit=1, within=within)
    row = page.records[0] if page.records else None
    fields = []
    for p in shape.properties:
        level = min(view.level(body.type, p.name), people_level(people, body.type, p.name), key=LEVELS.index)
        value = None
        if row is not None and level is Level.READABLE:
            value = row.values.get(p.name)
        elif row is not None and level is Level.MASKED:
            value = f"{stand_in_kind(f'{body.type}.{p.name}')}_1"
        fields.append(PreviewField(field=p.name, range=str(p.range), level=level, value=value))
    return Preview(key=row.key if row else None, fields=fields)
