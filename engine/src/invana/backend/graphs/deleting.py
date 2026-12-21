"""What deleting a Graph, a model, a World or a connection takes and what blocks it; and what goes with a node
type deleted from a draft.

Each returns a ``DeleteImpact``: ``blocked_by`` the separate things that use it,
``goes_with`` what it owns. The routes answer ``…/delete-impact`` with it and
check it with ``refuse_blocked`` before they delete::

    impact = await model_impact(session, graph, model)
    refuse_blocked(impact, f"The model {model.name}")
"""

import uuid

from pydantic import BaseModel
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import User
from invana.backend.ai.sessions import Session as AssistantSession
from invana.backend.boards.models import Board
from invana.backend.connectors.connections import Connection, database_counts, get_connection
from invana.backend.connectors.sources.llm.access import LlmDefault
from invana.backend.connectors.sources.tools.sign_in import OAuthPending
from invana.backend.connectors.storage import StorageSetting
from invana.backend.core.deleting import Blocker, DatabaseHeld, DeleteImpact, goes_with
from invana.backend.core.errors import NotFound
from invana.backend.graphdata.loads import Load
from invana.backend.graphdata.records import model_counts
from invana.backend.graphdata.run import Acting
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import IndexChoice, Model, ModelVersion, Property
from invana.backend.ontology.models.store import active_version, require_draft, version_content
from invana.backend.ontology.scope.conditions import WorldCondition
from invana.backend.ontology.scope.fields import WorldField
from invana.backend.ontology.scope.world import World, WorldHiddenType, WorldModel
from invana.backend.ontology.stitches import Stitch


async def _names(session: AsyncSession, query: Select) -> list[str]:
    return [str(n) for n in await session.scalars(query)]


def _stitch_name(stitch: Stitch) -> str:
    return stitch.name or f"{stitch.from_property} ≡ {stitch.to_property}"


async def graph_impact(session: AsyncSession, graph: Graph) -> DeleteImpact:
    """A Graph blocks on nothing; everything in it goes with it, the database's own data stays."""
    by_graph = {
        "model": select(Model.name).where(Model.graph_id == graph.id).order_by(Model.name),
        "world": select(World.name).where(World.graph_id == graph.id).order_by(World.name),
        "board": select(Board.title).where(Board.graph_id == graph.id).order_by(Board.title),
        "load": select(Load.source).where(Load.graph_id == graph.id).order_by(Load.created_at.desc()),
        "assistant_session": select(AssistantSession.title)
        .where(AssistantSession.graph_id == graph.id)
        .order_by(AssistantSession.updated_at.desc()),
    }
    found = {kind: await _names(session, query) for kind, query in by_graph.items()}
    stitches = [_stitch_name(s) for s in await session.scalars(select(Stitch).where(Stitch.graph_id == graph.id))]
    connection = await get_connection(session, graph.connection_id, graph.owner_id)
    held = database_counts(connection)
    return DeleteImpact(
        database=DatabaseHeld(nodes=held[0], edges=held[1], read_at=held[2]) if held else None,
        goes_with=[
            *goes_with("model", found["model"]),
            *goes_with("stitch", stitches),
            *goes_with("world", found["world"]),
            *goes_with("board", found["board"]),
            *goes_with("load", found["load"]),
            *goes_with("assistant_session", found["assistant_session"]),
        ],
    )


async def model_impact(session: AsyncSession, graph: Graph, model: Model) -> DeleteImpact:
    """A model is blocked by the Worlds that see it; its versions, stitches and loads go with it."""
    worlds = await session.scalars(
        select(World).join(WorldModel, WorldModel.world_id == World.id).where(WorldModel.model_id == model.id)
    )
    versions = await session.scalars(
        select(ModelVersion).where(ModelVersion.model_id == model.id).order_by(ModelVersion.number.desc())
    )
    stitches = await session.scalars(
        select(Stitch).where(or_(Stitch.from_model_id == model.id, Stitch.to_model_id == model.id))
    )
    loads = await _names(session, select(Load.source).where(Load.model_id == model.id).order_by(Load.created_at.desc()))
    return DeleteImpact(
        blocked_by=[Blocker(kind="world", id=w.id, name=w.name) for w in sorted(worlds, key=lambda w: w.name)],
        goes_with=[
            *goes_with("version", [f"v{v.number}" for v in versions]),
            *goes_with("stitch", [_stitch_name(s) for s in stitches]),
            *goes_with("load", loads),
        ],
    )


async def world_impact(session: AsyncSession, world: World) -> DeleteImpact:
    """A World is blocked by the boards that read it; nothing beyond its own scope goes with it."""
    boards = await session.scalars(select(Board).where(Board.world_id == world.id).order_by(Board.title))
    return DeleteImpact(blocked_by=[Blocker(kind="board", id=b.id, name=b.title) for b in boards])


async def connection_impact(session: AsyncSession, connection: Connection) -> DeleteImpact:
    """A connection is blocked by the Graph on it and the LLM defaults naming its LLMs; its sign-ins, LLM and tool
    switches and the storage settings that pick it go with it."""
    graphs = await session.scalars(select(Graph).where(Graph.connection_id == connection.id))
    defaults = await session.scalars(select(LlmDefault).where(LlmDefault.connection_id == connection.id))
    sign_ins = await _names(
        session,
        select(func.coalesce(OAuthPending.account, "pending")).where(OAuthPending.connection_id == connection.id),
    )
    storage = await _names(
        session,
        select(User.username)
        .join(StorageSetting, StorageSetting.user_id == User.id)
        .where(StorageSetting.connection_id == connection.id)
        .order_by(User.username),
    )
    return DeleteImpact(
        blocked_by=[
            *(Blocker(kind="graph", id=g.id, name=g.name) for g in graphs),
            *(
                Blocker(kind="llm_default", id=f"{d.user_id}:{d.job}", name=f"{d.job} · {d.llm}")
                for d in sorted(defaults, key=lambda d: d.job)
            ),
        ],
        goes_with=[
            *goes_with("sign_in", sign_ins),
            *goes_with("llm", sorted(connection.llm_access or {})),
            *goes_with("tool", sorted(connection.tool_access or {})),
            *goes_with("storage_setting", storage),
        ],
    )


class JoiningEdge(BaseModel):
    """A draft edge type that joins the node type, its ends by name."""

    name: str
    source: str
    target: str


class TypeRule(BaseModel):
    """One rule a property of the node type holds, as it reads: ``key``, ``unique``, ``between 0 and 10``."""

    property: str
    rule: str


class WorldUse(BaseModel):
    """A World that hides or filters on the node type, and how, as it reads."""

    name: str
    how: str


class TypeDeleteImpact(BaseModel):
    """What goes with a node type deleted from the draft; its records stay in the database."""

    type: str
    edge_types: list[JoiningEdge]  # the draft's edge types from or to it
    constraints: list[TypeRule]  # its key, unique, required, index and value rules
    worlds: list[WorldUse]  # the Worlds that hide it, filter on it or grow a neighbourhood from it
    records: int | None  # its label's count, from the model's counts; null when they do not count it (not active)


def _rules(prop: Property) -> list[str]:
    rules = [name for name, held in (("key", prop.key), ("unique", prop.unique), ("required", prop.required)) if held]
    if prop.index is not IndexChoice.NONE:
        rules.append(f"{prop.index.value} index")
    bounds = prop.constraint
    if bounds is not None:
        if bounds.min is not None and bounds.max is not None:
            rules.append(f"between {bounds.min} and {bounds.max}")
        elif bounds.min is not None:
            rules.append(f"at least {bounds.min}")
        elif bounds.max is not None:
            rules.append(f"at most {bounds.max}")
        if bounds.values:
            rules.append(f"one of {', '.join(bounds.values)}")
    return rules


async def _worlds_using(session: AsyncSession, graph: Graph, model: Model, key: uuid.UUID) -> list[WorldUse]:
    in_graph = World.graph_id == graph.id
    found: list[WorldUse] = []
    for name in await session.scalars(
        select(World.name)
        .join(WorldHiddenType)
        .where(in_graph, WorldHiddenType.model_id == model.id, WorldHiddenType.type_key == key)
    ):
        found.append(WorldUse(name=name, how="hides it"))
    for name, field, prop in await session.execute(
        select(World.name, WorldField.field, WorldField.property)
        .join(WorldField)
        .where(in_graph, WorldField.model_id == model.id, WorldField.type_key == key)
    ):
        found.append(WorldUse(name=name, how=f"filters on {prop} as its {field.value.replace('_', ' ')}"))
    for name in await session.scalars(
        select(World.name)
        .join(WorldCondition)
        .where(in_graph, WorldCondition.model_id == model.id, WorldCondition.type_key == key)
    ):
        found.append(WorldUse(name=name, how="filters it by a condition"))
    for world in await session.scalars(select(World).where(in_graph, World.neighbourhood.is_not(None))):
        seed = (world.neighbourhood or {}).get("seed") or {}
        if seed.get("model") == str(model.id) and seed.get("type") == str(key):
            found.append(WorldUse(name=world.name, how="grows its neighbourhood from it"))
    return sorted(found, key=lambda w: (w.name, w.how))


async def node_type_impact(acting: Acting, graph: Graph, model: Model, key: uuid.UUID) -> TypeDeleteImpact:
    """What goes with the node type ``key`` deleted from ``model``'s draft: the draft's edge types joining it, its
    rules, the Worlds that use it and its records as the model's counts read them; nothing changes. ``NotFound``
    when the draft has no node type ``key``."""
    session = acting.session
    draft = await version_content(session, await require_draft(session, model))
    names = {t.key: t.name for t in draft.node_types}
    node = next((t for t in draft.node_types if t.key == key), None)
    if node is None:
        raise NotFound(f"{model.name}'s draft has no node type {key}.")
    edges = [
        JoiningEdge(name=e.name, source=names.get(e.source_key, "?"), target=names.get(e.target_key, "?"))
        for e in draft.edge_types
        if key in (e.source_key, e.target_key)
    ]
    rules = [TypeRule(property=p.name, rule=r) for p in node.properties for r in _rules(p)]
    active = await active_version(session, model)
    counted = None
    if active is not None:
        was = next((t for t in (await version_content(session, active)).node_types if t.key == key), None)
        if was is not None:
            counts = await model_counts(acting, graph, model.name)
            counted = next((c.count for c in counts.types if c.kind == "node" and c.type == was.name), None)
    return TypeDeleteImpact(
        type=node.name,
        edge_types=edges,
        constraints=rules,
        worlds=await _worlds_using(session, graph, model, key),
        records=counted,
    )
