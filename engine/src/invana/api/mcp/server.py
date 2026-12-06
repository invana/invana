"""Invana's MCP server: ``POST /mcp``, Streamable HTTP answering JSON, over the tool registry.

A client signs in through the ``McpAuth`` seam (Invana's: the person's API key) as the agent its credential acts as;
every ``tools/call`` passes ``Limits`` first, before the call's own checks, so a call past the limit is
``mcp.rate_limited`` whatever the tool's mode; ``initialize``, ``tools/list`` and notifications are not counted.
``initialize`` starts a run, an ``assistant_sessions`` row with ``source: mcp``, no Graph and no turns, whose id is
the ``Mcp-Session-Id`` every later request carries. ``tools/list`` answers the
``ExposedTools``; ``tools/call`` runs one through ``call()`` as the agent, caller ``external``, under its job with no
cap, so its steps are the run's in Agents' Runs. A refusal is a tool result with ``isError``, as the assistant's LLM
reads one::

    POST /mcp  {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {...}}   → Mcp-Session-Id: <run id>
    POST /mcp  {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "find_records",
                "arguments": {"graph": "airways", "model": "Air", "type": "airport"}}}

No server-sent stream is offered: ``GET`` and ``DELETE`` are 405.
"""

import json
import uuid
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from invana import __version__
from invana.api.deps import call_record
from invana.api.errors import problem_response
from invana.api.mcp.seams import Caller, McpNoAgent
from invana.backend.ai.agents import Agent
from invana.backend.ai.runtime import TITLE_CHARS
from invana.backend.ai.sessions import Session, Source
from invana.backend.ai.tools import registry
from invana.backend.ai.tools.registry import ToolRun
from invana.backend.core.errors import InvanaError, NotAuthenticated, NotFound
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.gateway import Gateway

router = APIRouter(include_in_schema=False)

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")  # the ones spoken, newest first
SESSION_HEADER = "Mcp-Session-Id"
PICK_ONE = "pick one in Settings > Profile > API keys."
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602


def _error(message_id: Any, code: int, message: str, status: int = 200) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}, status)


def _result(message_id: Any, result: dict[str, Any], headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": message_id, "result": result}, headers=headers)


async def _start(request: Request, caller: Caller, params: dict[str, Any]) -> uuid.UUID:
    """Start the run an MCP session is: its agent the caller's, titled with the client's name."""
    client = params.get("clientInfo")
    name = client.get("name") if isinstance(client, dict) else None
    async with request.app.state.database.session() as session:
        agent = await session.get(Agent, caller.agent_id)
        if agent is None or agent.user_id != caller.principal.user_id:
            raise McpNoAgent(f"This credential's agent is gone; {PICK_ONE}")
        row = Session(
            user_id=caller.principal.user_id,
            llm="",
            title=str(name or "MCP client")[:TITLE_CHARS],
            agent_id=agent.id,
            source=Source.MCP,
        )
        session.add(row)
        await session.flush()
        return row.id


async def _run(request: Request, caller: Caller) -> tuple[ToolRun, Gateway]:
    """The run the request's ``Mcp-Session-Id`` names, as its tools run: the caller's, on the same agent; another
    is not found, so the client starts a new one."""
    try:
        run_id = uuid.UUID(request.headers[SESSION_HEADER])
    except ValueError:
        raise NotFound("No such MCP session; initialize a new one.") from None
    state = request.app.state
    async with state.database.session() as session:
        row = await session.get(Session, run_id)
        if (
            row is None
            or row.user_id != caller.principal.user_id
            or row.source is not Source.MCP
            or row.agent_id != caller.agent_id
        ):
            raise NotFound("No such MCP session; initialize a new one.")
        agent = await session.get(Agent, row.agent_id)
        assert agent is not None  # the session's agent is the caller's
    key = state.settings.encryption_key
    gate = Gateway(
        state.database,
        SecretBox(key),
        key,
        user_id=caller.principal.user_id,
        agent_id=agent.id,
        graph=None,
        session_id=row.id,
        outside=True,
    )
    await gate.begin()
    run = ToolRun(
        state.database,
        state.connector_pool,
        caller.principal,
        state.settings,
        call_record(request),
        session_id=row.id,
        reach=await gate.reach(None),
        gate=gate,
        skills=frozenset(agent.skills),
        agent_id=agent.id,
        caller="external",
        asked=state.services.ask_handler,
    )
    return run, gate


async def _call(request: Request, run: ToolRun, gate: Gateway, params: dict[str, Any]) -> dict[str, Any]:
    """Run one exposed tool; a tool not exposed is not found, and any refusal is the result, marked ``isError``."""
    name, arguments = params.get("name"), params.get("arguments") or {}
    exposed = request.app.state.services.exposed_tools.tools(run)
    try:
        if name not in exposed:
            raise NotFound(f"There is no tool {name}; the tools are {', '.join(exposed)}.")
        text, failed = (await registry.call(run, name, arguments)).text, False
    except InvanaError as error:
        text, failed = f"{error.code}: {error.detail}", True
    text = gate.stand_ins.swap_out(text)  # a value the session holds as a stand-in, inside a readable one too
    return {"content": [{"type": "text", "text": text}], "isError": failed}


class _Refused(Exception):
    """A message answered with a JSON-RPC error."""

    def __init__(self, code: int, message: str, status: int = 200) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _initialized(params: dict[str, Any]) -> dict[str, Any]:
    """What ``initialize`` answers: the protocol version the client asked for when spoken here, else the newest."""
    asked = params.get("protocolVersion")
    return {
        "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": "invana", "version": __version__},
    }


async def _answer(request: Request, caller: Caller, method: Any, params: dict[str, Any]) -> dict[str, Any]:
    """The result of one request after ``initialize``, on the run its ``Mcp-Session-Id`` names."""
    if SESSION_HEADER not in request.headers:
        raise _Refused(INVALID_REQUEST, f"{SESSION_HEADER} is required after initialize.", 400)
    run, gate = await _run(request, caller)
    match method:
        case "ping":
            return {}
        case "tools/list":
            tools = request.app.state.services.exposed_tools.tools(run).values()
            listed = [{"name": t.name, "description": t.description, "inputSchema": t.input_schema} for t in tools]
            return {"tools": listed}
        case "tools/call" if isinstance(params.get("name"), str) and isinstance(params.get("arguments", {}), dict):
            return await _call(request, run, gate, params)
        case "tools/call":
            raise _Refused(INVALID_PARAMS, "tools/call takes a name and an arguments object.")
        case _:
            raise _Refused(METHOD_NOT_FOUND, f"{method} is not served here.")


@router.post("/mcp")
async def mcp(request: Request) -> Response:
    """One JSON-RPC message from an MCP client, signed in, its tool calls within its limits."""
    services = request.app.state.services
    caller = await services.mcp_auth.caller(request)
    if caller is None:
        response = problem_response(NotAuthenticated, "Sign in with an API key.", request.state.request_id)
        response.headers["WWW-Authenticate"] = services.mcp_auth.challenge(request)
        return response
    if caller.agent_id is None:
        raise McpNoAgent(f"This API key acts as no agent; {PICK_ONE}")
    message_id = None
    try:
        try:
            message = json.loads(await request.body())
        except ValueError:
            raise _Refused(PARSE_ERROR, "The body is not JSON.", 400) from None
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise _Refused(INVALID_REQUEST, "One JSON-RPC 2.0 message per request.", 400)
        if "method" not in message or "id" not in message:  # a notification or a response: nothing to answer
            return Response(status_code=202)
        message_id, method = message["id"], message["method"]
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if method == "tools/call":
            await services.limits.allow(caller)
        if method == "initialize":
            run_id = await _start(request, caller, params)
            return _result(message_id, _initialized(params), {SESSION_HEADER: str(run_id)})
        return _result(message_id, await _answer(request, caller, method, params))
    except _Refused as refused:
        return _error(message_id, refused.code, refused.message, refused.status)


@router.api_route("/mcp", methods=["GET", "DELETE"])
async def no_stream() -> Response:
    """No server-sent stream to open and no session state to end: only POST is served."""
    return Response(status_code=405, headers={"Allow": "POST"})
