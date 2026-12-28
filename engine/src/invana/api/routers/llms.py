"""An LLM provider's LLMs, their switches, Try, and the default LLM for each job.

A person lists the LLMs of their own providers, each with whether it is in use,
whether the provider still offers it and the jobs it is the default for, and
switches them on and off. ``generate`` answers through the guard, so the LLM
must be in use, and each call is recorded with its LLM and tokens. A person sets
their default LLM per job, recorded as ``llm_defaults_changed``.
"""

import time
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep, call_record
from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessAction
from invana.backend.connectors.connections import Connection, get_connection, list_connections
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.access import (
    Job,
    LlmSwitch,
    jobs_using,
    list_defaults,
    set_default,
    set_llm_access,
)
from invana.backend.connectors.sources.llm.base import (
    DEFAULT_MAX_TOKENS,
    MAX_TOKENS,
    Generated,
    Llm,
    LlmProvider,
    Message,
)
from invana.backend.core.errors import PermissionDenied, ValidationFailed
from invana.backend.policies.gateway import Gateway, as_text
from invana.backend.policies.models import StepKind, StepState

router = APIRouter(tags=["llms"])


class LlmOut(Llm):
    """An LLM, whether it is in use, and the jobs it is the default for."""

    in_use: bool
    used_by: list[Job]


class LlmAccessIn(BaseModel):
    """LLMs to switch on or off; null forgets one."""

    llms: dict[str, LlmSwitch | None]


class TextIn(BaseModel):
    """One turn of text; tool calls are the assistant's, never sent from here."""

    role: Literal["system", "user", "assistant"]
    text: str = Field(min_length=1)


class GenerateIn(BaseModel):
    """One request to one LLM."""

    llm: str
    messages: list[TextIn] = Field(min_length=1)
    max_tokens: Annotated[int, Field(ge=1, le=MAX_TOKENS)] = DEFAULT_MAX_TOKENS


class DefaultOut(BaseModel):
    """The default LLM for a job, or null."""

    connection_id: uuid.UUID
    connection: str
    llm: str


class DefaultsOut(BaseModel):
    """Every job's default LLM, and the LLMs in use on every provider to pick from."""

    defaults: dict[Job, DefaultOut | None]
    choices: list[DefaultOut]


class DefaultIn(BaseModel):
    """An LLM in use on a connection."""

    connection_id: uuid.UUID
    llm: str


def _pool(request: Request) -> ConnectorPool:
    return request.app.state.connector_pool


async def _provider(
    request: Request, database: DatabaseDep, connection_id: uuid.UUID, principal: Principal
) -> tuple[Connection, Guarded]:
    async with database.session() as session:
        connection = await get_connection(session, connection_id, principal.user_id)
    guarded = await _pool(request).guarded(connection, principal, call_record(request))
    if not isinstance(guarded.connector, LlmProvider):
        raise ValidationFailed(f"{connection.name!r} is not an LLM provider.")
    return connection, guarded


async def _llms_out(
    database: DatabaseDep, principal: Principal, connection: Connection, offered: list[Llm]
) -> list[LlmOut]:
    stored = connection.llm_access or {}
    known = {llm.id for llm in offered}
    retired = [Llm(id=i, title=i, retired=True) for i in sorted(stored) if i not in known]
    async with database.session() as session:
        used = await jobs_using(session, principal.user_id, connection.id)
    out = []
    for llm in [*offered, *retired]:
        switch = stored.get(llm.id, {})
        out.append(
            LlmOut(
                **llm.model_dump(),
                in_use=bool(switch.get("in_use")),
                used_by=used.get(llm.id, []),
            )
        )
    return out


@router.get("/api/connections/{connection_id}/llms")
async def llms(
    connection_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> list[LlmOut]:
    """The provider's LLMs, and those it no longer offers, each with its switches and the jobs using it."""
    connection, provider = await _provider(request, database, connection_id, principal)
    return await _llms_out(database, principal, connection, await provider.llms())


@router.patch("/api/connections/{connection_id}/llms")
async def set_llms(
    connection_id: uuid.UUID,
    body: LlmAccessIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> list[LlmOut]:
    """Switch LLMs on or off; an LLM the provider does not offer is refused unless forgotten."""
    connection, provider = await _provider(request, database, connection_id, principal)
    offered = await provider.llms()
    unknown = sorted(i for i, s in body.llms.items() if s is not None and i not in {llm.id for llm in offered})
    if unknown:
        raise ValidationFailed(f"{connection.name!r} offers no LLM named {', '.join(map(repr, unknown))}.")
    async with database.session() as session:
        connection = await set_llm_access(session, connection_id, principal.user_id, body.llms)
    await recorder.record(
        AccessAction.CONNECTION_UPDATED,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={
            "name": connection.name,
            "kind": connection.kind,
            "llm_access": {k: v.model_dump(mode="json") if v else None for k, v in body.llms.items()},
        },
    )
    return await _llms_out(database, principal, connection, offered)


@router.post("/api/connections/{connection_id}/generate")
async def generate(
    connection_id: uuid.UUID, body: GenerateIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> Generated:
    """One answer from an LLM in use, through the gateway as a step with no agent; recorded with its tokens."""
    connection, provider = await _provider(request, database, connection_id, principal)
    messages = [Message(role=m.role, text=m.text) for m in body.messages]
    settings = request.app.state.settings
    gate = Gateway(
        database,
        request.app.state.secret_box,
        settings.encryption_key,
        user_id=principal.user_id,
        agent_id=None,
        graph=None,
    )
    sent = as_text([m.model_dump() for m in messages])
    step = await gate.open(StepKind.LLM, connection, body.llm, sent=sent)
    began = time.perf_counter()
    try:
        answer = await provider.generate(llm=body.llm, messages=messages, max_tokens=body.max_tokens)
    except PermissionDenied as error:
        await gate.switched_off(step, error, connection, body.llm, took_ms=(time.perf_counter() - began) * 1000)
        raise
    except BaseException:
        await gate.settle(step, StepState.FAILED, took_ms=(time.perf_counter() - began) * 1000)
        raise
    await gate.settle(
        step,
        StepState.SENT,
        tokens_in=answer.tokens_in,
        tokens_out=answer.tokens_out,
        took_ms=(time.perf_counter() - began) * 1000,
    )
    return answer


@router.get("/api/llm-defaults")
async def defaults(principal: CurrentPrincipal, database: DatabaseDep) -> DefaultsOut:
    """The caller's default for every job, or null, and every LLM in use to pick from; no provider is called."""
    async with database.session() as session:
        found = await list_defaults(session, principal.user_id)
        providers = await list_connections(session, principal.user_id)
    return DefaultsOut(
        defaults={
            job: DefaultOut(connection_id=one[0].id, connection=one[0].name, llm=one[1]) if one else None
            for job, one in found.items()
        },
        choices=[
            DefaultOut(connection_id=c.id, connection=c.name, llm=llm)
            for c in providers
            for llm, switch in sorted((c.llm_access or {}).items())
            if switch.get("in_use")
        ],
    )


@router.put("/api/llm-defaults")
async def set_defaults(
    body: dict[Job, DefaultIn | None],
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> DefaultsOut:
    """Set or clear the caller's default LLM per job given; each must be in use, the assistant's must take tools."""
    changed: dict[str, Any] = {}
    picked_assistant = body.get(Job.ASSISTANT)
    if picked_assistant:
        _, provider = await _provider(request, database, picked_assistant.connection_id, principal)
        offered = {llm.id: llm for llm in await provider.llms()}
        if picked_assistant.llm in offered and not offered[picked_assistant.llm].tools:
            raise ValidationFailed(
                f"{picked_assistant.llm} takes no tools, so it cannot run the assistant; pick one that does."
            )
    async with database.session() as session:
        for job, picked in body.items():
            await set_default(
                session,
                principal.user_id,
                job,
                picked.connection_id if picked else None,
                picked.llm if picked else None,
            )
            if picked:
                connection = await get_connection(session, picked.connection_id, principal.user_id)
                changed[job.value] = {"connection": connection.name, "llm": picked.llm}
            else:
                changed[job.value] = None
    await recorder.record(
        AccessAction.LLM_DEFAULTS_CHANGED,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail=changed,
    )
    return await defaults(principal, database)
