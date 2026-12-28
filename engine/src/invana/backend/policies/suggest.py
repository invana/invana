"""A policy drafted from an agent's instructions, and how well each policy fits that agent's job.

``suggest`` asks the person's LLM for drafting models (else their assistant LLM) to read the instructions beside a
catalogue of their Graphs' fields and their MCP servers' tools, and answer which the job needs and which it must
never see ("Never name a person" → Person Hidden), each with the words it read that from. Only names the LLM
provider's cap lets through are sent, never a value, and the call is a gateway step. With no such LLM, no cap, or
an answer that cannot be read, it falls back to the names the instructions spell out. A suggested tool is never
allowed: it is ``deny`` until the person allows it::

    draft = await suggest(ctx, principal, agent_id=agent.id)     # Suggestion: tabs, why, source, to_allow
    fits = await fit(ctx, principal, agent_id=agent.id)          # every policy: fits · short · more, and why
"""

import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai.agents import Agent
from invana.backend.connectors.connections import Connection, connector_kind, list_connections
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.access import Job, in_use, list_defaults
from invana.backend.connectors.sources.llm.base import Message
from invana.backend.connectors.sources.tools.base import ToolConnector
from invana.backend.core.db import Database
from invana.backend.core.errors import InvanaError, PermissionDenied
from invana.backend.core.logging import get_logger
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.store import actives
from invana.backend.policies.compiled import Policy, Reach, attached, graph_view, load_policy
from invana.backend.policies.errors import PolicyNotFound
from invana.backend.policies.gateway import Gateway, as_text
from invana.backend.policies.models import LEVELS, AccessPolicy, FileAccess, Level, Mode, StepKind, StepState
from invana.backend.policies.overview import map_model
from invana.backend.policies.starter import ensure_starter
from invana.backend.policies.store import FieldLevel, ModelLevel, PolicyIn, ToolMode, own_policy, visible

log = get_logger(__name__)

ANSWER_TOKENS = 2_000
SHOWN = 5  # the fields a fit names; the rest are counted


@dataclass
class Drafting:
    """What drafting reaches: the app database, the connections and the key for what a step sends."""

    database: Database
    pool: ConnectorPool
    box: SecretBox
    key: str


class Suggestion(PolicyIn):
    """A draft policy, why each row is in it, how it was made, and the tools the person must allow."""

    why: dict[str, str] = Field(default_factory=dict)  # a field target or server/tool → the words it came from
    source: Literal["llm", "names"]
    to_allow: list[str] = Field(default_factory=list)  # server/tool: needed, left deny; refused until allowed
    lines: int = 0  # lines of the instructions it read


@dataclass(frozen=True)
class _Field:
    graph: Graph
    model: Model
    type_name: str
    prop: str
    range: str

    @property
    def target(self) -> str:
        return f"{self.model.name}.{self.type_name}.{self.prop}"


@dataclass(frozen=True)
class _Tool:
    server: Connection
    name: str
    verb: str
    description: str


async def _catalogue(
    session: AsyncSession, drafting: Drafting, principal: Principal
) -> tuple[list[tuple[Graph, list[tuple[Model, Content]]]], list[_Field], list[_Tool]]:
    graphs, fields = [], []
    for graph in await session.scalars(select(Graph).where(Graph.owner_id == principal.user_id).order_by(Graph.name)):
        models = await actives(session, graph)
        graphs.append((graph, models))
        for model, content in models:
            for t in [*content.node_types, *content.edge_types]:
                fields.extend(_Field(graph, model, t.name, p.name, p.range.value) for p in t.properties)
    tools = []
    for c in await list_connections(session, principal.user_id):
        if not issubclass(connector_kind(c.kind), ToolConnector):
            continue
        try:
            server = await drafting.pool.guarded(c, principal)
            offered = await server.connector.tools()
        except InvanaError, OSError:
            offered = []  # a server that does not answer offers nothing to suggest
        tools.extend(_Tool(c, t.name, t.kind.value, t.description) for t in offered)
    return graphs, fields, tools


WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> set[str]:
    found = set(WORD.findall(text.lower()))
    return found | {w[:-1] for w in found if len(w) > 3 and w.endswith("s")}


def _named(name: str, words: set[str]) -> bool:
    """Whether ``name`` (``CarePlan``, ``care_plan``) is in ``words``, whole or as its parts."""
    parts = [p.lower() for p in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", name)]
    return name.lower() in words or (bool(parts) and all(p in words for p in parts))


def _by_names(agent: Agent, fields: list[_Field], tools: list[_Tool]) -> Suggestion:
    """The fields and tools the instructions spell out by name: the fallback when no LLM may read them."""
    words = _words(agent.instructions)
    out = Suggestion(name=f"{agent.name} job", source="names")
    for f in fields:
        if _named(f.prop, words) and (_named(f.type_name, words) or _named(f.model.name, words)):
            out.fields.append(FieldLevel(graph=f.graph.name, target=f.target, level=Level.READABLE))
            out.why[f.target] = f"names {f.type_name} and {f.prop}"
    for t in tools:
        if _named(t.name, words):
            out.tools.append(ToolMode(connection_id=t.server.id, tool=t.name, mode=Mode.DENY))
            out.why[f"{t.server.name}/{t.name}"] = f"names {t.name}"
    return out


SYSTEM = """You draft an access policy for an agent from its instructions.
Reply with one JSON object and nothing else:
{"fields": [{"target": "Model.Type.field", "level": "readable|masked|hidden", "why": "the words you read it from"}],
 "tools": [{"tool": "server/tool", "why": "the words you read it from"}]}
Use only names from the catalogue. readable: the job needs the value. masked: it needs to tell values apart but
never to see them (a person's name it must not print). hidden: the instructions forbid it. Leave every other field
out: it stays as its name only. A tool goes in only when the instructions say to do what it does."""


async def _ask_llm(
    session: AsyncSession,
    drafting: Drafting,
    principal: Principal,
    agent: Agent,
    catalogue_of: tuple[list[tuple[Graph, list[tuple[Model, Content]]]], list[_Field], list[_Tool]],
) -> Suggestion | None:
    """The LLM's draft, or None when there is no LLM for drafting, it has no cap, or its answer cannot be read.

    Only the names its cap lets through are sent: no field the cap hides, and no tool the
    cap leaves off. A tool not sent is matched by the names the instructions spell out, as without an LLM.
    """
    graphs, fields, tools = catalogue_of
    defaults = await list_defaults(session, principal.user_id)
    picked = defaults[Job.DRAFT_MODELS] or defaults[Job.ASSISTANT]
    if picked is None or not in_use(*picked):
        return None
    connection, llm = picked
    gate = Gateway(drafting.database, drafting.box, drafting.key, user_id=principal.user_id, agent_id=None, graph=None)
    cap = await load_policy(session, await attached(session, connection_id=connection.id) or uuid.UUID(int=0))
    if cap is None:
        return None  # a destination with no cap is sent nothing, not even a field's name
    reach = {
        g.id: Reach(
            job=cap,
            cap=cap,
            job_view=(v := graph_view(cap, g.id, models)),
            cap_view=v,
        )
        for g, models in graphs
    }
    shown = [f for f in fields if not reach[f.graph.id].field(f"{f.model.name}.{f.type_name}", f.prop).level.unnamed]
    offered = [t for t in tools if cap.tool(t.server.id, t.name) is not Mode.DENY]
    catalogue = "\n".join(
        [f"- {f.target} ({f.range})" for f in shown]
        + [f"- {t.server.name}/{t.name} ({t.verb}): {t.description}" for t in offered]
    )
    messages = [
        Message(role="system", text=SYSTEM),
        Message(role="user", text=f"Instructions:\n{agent.instructions}\n\nCatalogue:\n{catalogue}"),
    ]
    carried = {f.target: Level.METADATA_ONLY for f in shown}
    step = await gate.open(
        StepKind.LLM, connection, llm, fields=carried, sent=as_text([m.model_dump() for m in messages])
    )
    began = time.perf_counter()
    try:
        provider = await drafting.pool.guarded(connection, principal)
        answer = await provider.generate(llm=llm, messages=messages, max_tokens=ANSWER_TOKENS)
    except PermissionDenied as error:
        await gate.switched_off(step, error, connection, llm, took_ms=(time.perf_counter() - began) * 1000)
        log.info("suggest_llm_failed", error=error.detail)
        return None
    except InvanaError as error:
        await gate.settle(step, StepState.FAILED, took_ms=(time.perf_counter() - began) * 1000)
        log.info("suggest_llm_failed", error=error.detail)
        return None
    await gate.settle(
        step,
        StepState.SENT,
        tokens_in=answer.tokens_in,
        tokens_out=answer.tokens_out,
        took_ms=(time.perf_counter() - began) * 1000,
    )
    out = _read(answer.text, agent, shown, offered)
    if out is not None:
        by_names = _by_names(agent, [], [t for t in tools if t not in offered])
        out.tools += by_names.tools
        out.why |= by_names.why
    return out


def _read(text: str, agent: Agent, fields: list[_Field], tools: list[_Tool]) -> Suggestion | None:
    """The LLM's JSON as a draft, keeping only names the catalogue holds; None when it is not JSON."""
    found = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(found.group(0)) if found else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return None
    by_target = {f.target: f for f in fields}
    by_tool = {f"{t.server.name}/{t.name}": t for t in tools}
    out = Suggestion(name=f"{agent.name} job", source="llm")
    for row in data.get("fields") or []:
        if not isinstance(row, dict) or (f := by_target.get(str(row.get("target")))) is None:
            continue
        try:
            level = Level(str(row.get("level")))
        except ValueError:
            continue
        out.fields.append(FieldLevel(graph=f.graph.name, target=f.target, level=level))
        out.why[f.target] = str(row.get("why") or "")[:200]
    for row in data.get("tools") or []:
        if isinstance(row, dict) and (t := by_tool.get(str(row.get("tool")))) is not None:
            out.tools.append(ToolMode(connection_id=t.server.id, tool=t.name, mode=Mode.DENY))
            out.why[f"{t.server.name}/{t.name}"] = str(row.get("why") or "")[:200]
    return out


def _finish(out: Suggestion, fields: list[_Field]) -> Suggestion:
    """Add each model a field is drafted for, at Metadata only, and list the tools to allow."""
    seen = set()
    by_target = {f.target: f for f in fields}
    for row in out.fields:
        f = by_target[row.target]
        if (f.graph.name, f.model.name) not in seen:
            seen.add((f.graph.name, f.model.name))
            out.models.append(ModelLevel(graph=f.graph.name, model=f.model.name))
    out.to_allow = [k for k in out.why if k not in by_target]  # every suggested tool starts deny
    return out


async def _agent(session: AsyncSession, principal: Principal, agent_id: uuid.UUID) -> Agent:
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise PolicyNotFound("No such agent.")
    return agent


async def suggest(
    session: AsyncSession, drafting: Drafting, principal: Principal, *, agent_id: uuid.UUID
) -> Suggestion:
    """A draft policy from the agent's instructions, by the person's LLM when it may read the names, else by the
    names the instructions spell out; nothing is saved and no tool is allowed."""
    agent = await _agent(session, principal, agent_id)
    found = await _catalogue(session, drafting, principal)
    _, fields, tools = found
    out = await _ask_llm(session, drafting, principal, agent, found) or _by_names(agent, fields, tools)
    return _finish(out, fields).model_copy(update={"lines": len(agent.instructions.splitlines())})


class CoveredModel(BaseModel):
    """A model a policy reaches, and how many of its fields it gives above None."""

    graph: str
    model: str
    field_count: int


class Covers(BaseModel):
    """What a policy covers: its models with their field counts, the paths it opens and the tools it does not deny."""

    models: list[CoveredModel]
    paths: list[str]
    tools: list[str]


class Fit(BaseModel):
    """How one policy fits the agent's job: what it lacks, what it gives beyond it, and the steps it would refuse."""

    policy_id: uuid.UUID
    policy: str
    verdict: Literal["fits", "short", "more", "short_and_more"]
    short: list[str]  # fields the job needs above what the policy gives, the first few
    more: list[str]  # fields the policy gives values of that the job does not need, the first few
    more_count: int
    refused: list[str]  # "server/tool" the job needs and the policy leaves off
    covers: Covers


type _Catalogue = tuple[list[tuple[Graph, list[tuple[Model, Content]]]], list[_Field], list[_Tool]]


def _fit_of(policy: Policy, found: _Catalogue, draft: Suggestion) -> Fit:
    """How ``policy`` fits the job ``draft`` describes, over the caller's Graphs and tools ``found``."""
    graphs, fields, tools = found
    wanted = {f.target: f.level for f in draft.fields}
    by_graph = {g.id: (g, models) for g, models in graphs}
    servers = {t.server.id: t.server.name for t in tools}
    views = {g.id: graph_view(policy, g.id, models) for g, models in graphs}
    short, more = [], []
    for f in fields:
        gives = views[f.graph.id].level(f"{f.model.name}.{f.type_name}", f.prop)
        need = wanted.get(f.target)
        if need is not None and LEVELS.index(gives) < LEVELS.index(need):
            short.append(f.target)
        elif (need is None and gives in (Level.MASKED, Level.READABLE)) or (
            need is not None and LEVELS.index(gives) > LEVELS.index(need)
        ):
            more.append(f.target)
    refused = [
        f"{servers.get(t.connection_id, '')}/{t.tool}"
        for t in draft.tools
        if policy.tool(t.connection_id, t.tool) is not Mode.ALLOW
    ]
    verdict = (
        "short_and_more" if (short or refused) and more else "short" if short or refused else "more" if more else "fits"
    )
    covered = []
    for reached in policy.models:
        graph, models = by_graph.get(reached.graph_id, (None, []))
        if graph is not None and any(m.id == reached.model_id for m, _ in models):
            m = map_model(policy, graph, models, reached)
            covered.append(CoveredModel(graph=m.graph, model=m.model, field_count=m.field_count))
    return Fit(
        policy_id=policy.id,
        policy=policy.name,
        verdict=verdict,  # type: ignore[arg-type]
        short=short[:SHOWN],
        more=more[:SHOWN],
        more_count=len(more),
        refused=refused,
        covers=Covers(
            models=covered,
            paths=[glob for rows in policy.paths.values() for glob, access in rows if access is not FileAccess.NONE],
            tools=sorted(t for modes in policy.tools.values() for t, mode in modes.items() if mode is not Mode.DENY),
        ),
    )


async def fit(session: AsyncSession, drafting: Drafting, principal: Principal, *, agent_id: uuid.UUID) -> list[Fit]:
    """The caller's policies and the built-in against the agent's drafted job, best fit first."""
    agent = await _agent(session, principal, agent_id)
    await ensure_starter(session)
    found = await _catalogue(session, drafting, principal)
    _, fields, tools = found
    draft = _finish(
        await _ask_llm(session, drafting, principal, agent, found) or _by_names(agent, fields, tools), fields
    )
    out = []
    for row in await session.scalars(
        select(AccessPolicy).where(visible(principal)).order_by(AccessPolicy.builtin.desc(), AccessPolicy.name)
    ):
        policy = await load_policy(session, row.id)
        assert policy is not None
        out.append(_fit_of(policy, found, draft))
    order = {"fits": 0, "more": 1, "short": 2, "short_and_more": 3}
    return sorted(out, key=lambda f: (order[f.verdict], len(f.short), f.more_count))


class AgentFit(BaseModel):
    """How one policy fits one agent's job, drafted from its instructions by names only."""

    agent_id: uuid.UUID
    verdict: Literal["fits", "short", "more", "short_and_more"]
    short: list[str]  # fields its job needs above what the policy gives, the first few
    refused: list[str]  # "server/tool" its job needs and the policy leaves off


async def fits_of_policy(
    session: AsyncSession, drafting: Drafting, principal: Principal, policy_id: uuid.UUID
) -> list[AgentFit]:
    """One of the caller's policies against each of their agents' jobs; drafted by names, so no LLM is called."""
    row = await own_policy(session, principal, policy_id)
    policy = await load_policy(session, row.id)
    assert policy is not None
    found = await _catalogue(session, drafting, principal)
    _, fields, tools = found
    out = []
    for agent in await session.scalars(
        select(Agent).where(Agent.user_id == principal.user_id).order_by(Agent.builtin_key.is_(None), Agent.name)
    ):
        f = _fit_of(policy, found, _finish(_by_names(agent, fields, tools), fields))
        out.append(AgentFit(agent_id=agent.id, verdict=f.verdict, short=f.short, refused=f.refused))
    return out
