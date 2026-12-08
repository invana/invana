"""``web.propose``: the ``page_set.create``, ``page_set.change`` and ``page_set.fetch`` proposal kinds.

Registered through ``invana.tools``. An agent holding ``web.propose`` (add it to the Model built-in on its Skills tab)
proposes a page set and its fetch; nothing is saved or fetched until the person accepts the step, and accepting calls
the function the route calls, as the person. The connection is named in ``args``; a page set's fit is in the
session's Graph unless it names another::

    result = await call(run, "propose", {"summary": "Collect competitors", "steps": [
        {"kind": "page_set.create", "args": {"connection": "crw", "name": "competitors", "urls": [...],
                                             "fit": {"model": "Landscape", "root": "company"}}},
        {"kind": "page_set.fetch", "args": {"connection": "crw", "page_set": "competitors"}},
    ]})

A fetch step waits for the create or change step of its page set in the same proposal.
"""

import uuid
from typing import TYPE_CHECKING, Any

from invana.backend.ai.proposals import Planned, ProposalStep, Proposing, Stale, StepState, Written
from invana.backend.ai.tools.registry import kind, skill
from invana.backend.connectors.connections import Connection
from invana.backend.core.errors import ValidationFailed
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana_web.sets import PageSetIn, PageSetPatch, change_set, create_set, plan_of, read_sets, start_fetch, web

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context

WEB_PROPOSE = skill("web.propose", "Propose web page sets")
KIND = "web-pages"


class CreateIn(PageSetIn):
    model_config = ConfigDict(extra="forbid")

    connection: str = Field(description="The Web pages connection's name.")


class ChangeIn(PageSetPatch):
    model_config = ConfigDict(extra="forbid")

    connection: str
    page_set: str


class FetchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection: str
    page_set: str


async def _connection(session: AsyncSession, owner: uuid.UUID, name: str, i: int) -> Connection:
    found = await session.scalar(select(Connection).where(Connection.owner_id == owner, Connection.name == name))
    if found is None or found.kind != KIND:
        raise ValidationFailed(f"Step {i}: you have no Web pages connection named {name}.")
    return found


def _with_graph(fit: Any, p: Proposing) -> None:
    if fit is not None and not fit.graph and p.graph is not None:
        fit.graph = p.graph.name


async def check_sets(p: Proposing, written: list[Written]) -> None:
    """Check each page set step against its model and order a fetch after the step that makes or changes its set."""
    first = len(p.planned) + 1
    made: dict[tuple[str, str], int] = {}
    for offset, w in enumerate(written):
        args = w.args
        assert isinstance(args, CreateIn | ChangeIn | FetchIn)
        connection = await _connection(p.session, p.principal.user_id, args.connection, w.i)
        name = args.name if isinstance(args, CreateIn) else args.page_set
        target = {"connection": connection.name, "connection_id": str(connection.id), "page_set": name}
        plan = Planned(w.step.kind, target, args.model_dump(mode="json", exclude_unset=True))
        if isinstance(args, CreateIn | ChangeIn):
            _with_graph(args.fit, p)
            plan.args = args.model_dump(mode="json", exclude_unset=True) | (
                {"fit": args.fit.model_dump(mode="json")} if args.fit else {}
            )
            if args.fit is not None:
                try:
                    await plan_of(p.session, p.principal, args.fit)
                except ValidationFailed as error:
                    plan.issues.append(error.detail)
            made[(connection.name, name)] = first + offset
        elif (connection.name, name) in made:
            plan.after.add(made[(connection.name, name)])
        p.planned.append(plan)


async def _guarded(session: AsyncSession, ctx: Context, step: ProposalStep) -> tuple[Connection, Any]:
    connection = await session.get(Connection, uuid.UUID(step.target["connection_id"]))
    if connection is None or connection.owner_id != ctx.principal.user_id:
        raise Stale(f"The connection {step.target['connection']} is gone.")
    guarded = await ctx.pool.guarded(connection, ctx.principal, ctx.record)
    web(guarded)
    return connection, guarded


async def accept_set(
    session: AsyncSession, ctx: Context, step: ProposalStep, steps: list[ProposalStep]
) -> dict[str, Any]:
    """Make, change or fetch the page set as the person, through the function the route calls."""
    for n in step.base.get("after", []):
        needed = next(s for s in steps if s.n == n)
        if needed.state in (StepState.REJECTED, StepState.STALE):
            raise Stale(f"Step {n}, which it needs, was {needed.state.value}.")
    connection, guarded = await _guarded(session, ctx, step)
    args = {k: v for k, v in step.args.items() if k not in ("connection", "page_set")}
    name = step.target["page_set"]
    if step.kind == "page_set.create":
        made = await create_set(session, guarded, ctx.principal, PageSetIn.model_validate(args))
        return {"page_set": made.name}
    if step.kind == "page_set.change":
        changed = await change_set(session, guarded, ctx.principal, name, PageSetPatch.model_validate(args))
        return {"page_set": changed.name}
    if name not in await read_sets(await web(guarded).folder_files()):
        raise Stale(f"{connection.name} has no page set {name}.")
    record = await start_fetch(session, ctx.database, connection, guarded, ctx.principal, name)
    return {"page_set": name, "fetch": record.id}


for name, args, hint in (
    (
        "page_set.create",
        CreateIn,
        "{connection, name, urls | crawl_root | queries, page_limit?, "
        "fit: {model, root, many?, follow?: [{edge, source, direction?}]}}",
    ),
    ("page_set.change", ChangeIn, "{connection, page_set, and the fields to change}"),
    ("page_set.fetch", FetchIn, "{connection, page_set}; after the step that makes or changes it"),
):
    kind(name, WEB_PROPOSE, args, hint, check_sets, accept_set, graph=True)
