"""What deleting a Graph, a model, a World or a connection takes and what blocks it.

Each returns a ``DeleteImpact``: ``blocked_by`` the separate things that use it,
``goes_with`` what it owns. The routes answer ``…/delete-impact`` with it and
check it with ``refuse_blocked`` before they delete::

    impact = await model_impact(session, graph, model)
    refuse_blocked(impact, f"The model {model.name}")
"""

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import User
from invana.backend.ai.sessions import Session as AssistantSession
from invana.backend.boards.models import Board
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.sources.llm.access import LlmDefault
from invana.backend.connectors.sources.tools.sign_in import OAuthPending
from invana.backend.connectors.storage import StorageSetting
from invana.backend.core.deleting import Blocker, DeleteImpact, goes_with
from invana.backend.graphdata.loads import Load
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Model, ModelVersion
from invana.backend.ontology.scope.guardrails import Guardrail
from invana.backend.ontology.scope.world import World, WorldModel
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
        "guardrail": select(Guardrail.name).where(Guardrail.graph_id == graph.id).order_by(Guardrail.name),
        "board": select(Board.title).where(Board.graph_id == graph.id).order_by(Board.title),
        "load": select(Load.source).where(Load.graph_id == graph.id).order_by(Load.created_at.desc()),
        "assistant_session": select(AssistantSession.title)
        .where(AssistantSession.graph_id == graph.id)
        .order_by(AssistantSession.updated_at.desc()),
    }
    found = {kind: await _names(session, query) for kind, query in by_graph.items()}
    stitches = [_stitch_name(s) for s in await session.scalars(select(Stitch).where(Stitch.graph_id == graph.id))]
    return DeleteImpact(
        goes_with=[
            *goes_with("model", found["model"]),
            *goes_with("stitch", stitches),
            *goes_with("world", found["world"]),
            *goes_with("guardrail", found["guardrail"]),
            *goes_with("board", found["board"]),
            *goes_with("load", found["load"]),
            *goes_with("assistant_session", found["assistant_session"]),
        ]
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
