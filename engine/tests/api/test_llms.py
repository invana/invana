"""LLM providers: an LLM is switched on per role, answers through the guard, and its tokens are counted.

Runs against ``ollama-test`` from the compose ``test`` profile (``qwen2.5:0.5b``),
through both the ``ollama`` kind and the ``openai-compatible`` kind on its
``/v1``, with and without tools. The Anthropic kinds reach the real API only
when ``ANTHROPIC_API_KEY`` is set; ``claude-agent-sdk`` refusing tools needs no
key, as nothing is sent.
"""

import asyncio
import json
import os
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from invana.backend.access.roles import Role
from invana.backend.connectors.guard import Access, Guarded
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.llm.base import LlmTakesNoTools, Message, ToolSpec
from tests.api.test_connections import _bearer
from tests.conftest import Account

OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
LLM = "qwen2.5:0.5b"
NO_TOOLS = "all-minilm:latest"
ASK = {"llm": LLM, "messages": [{"role": "user", "text": "Say hi."}], "max_tokens": 8}


@pytest.fixture(autouse=True)
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")


def _add(client: TestClient, admin: dict[str, str], kind: str, url: str) -> str:
    body = {"name": kind, "kind": kind, "config": {"url": url}}
    return f"/api/connections/{client.post('/api/connections', json=body, headers=admin).json()['id']}"


def test_an_llm_answers_only_once_switched_on_and_its_tokens_are_counted(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    connection = _add(client, admin, "ollama", OLLAMA)

    listed = client.get(f"{connection}/llms", headers=analyst).json()
    off = client.post(f"{connection}/generate", json=ASK, headers=admin)
    switched = client.patch(f"{connection}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin).json()
    by_analyst = client.patch(f"{connection}/llms", json={"llms": {LLM: None}}, headers=analyst)
    answered = client.post(f"{connection}/generate", json=ASK, headers=admin)
    stats = client.get(f"{connection}/stats", headers=admin).json()
    usage = client.get(f"{connection}/usage", headers=admin).json()

    assert [{k: v for k, v in llm.items() if k != "loaded"} for llm in listed if llm["id"] == LLM] == [
        {
            "id": LLM,
            "title": LLM,
            "context_tokens": 32768,
            "retired": False,
            "tools": True,
            "in_use": False,
            "roles": {"analyst": False, "modeller": False, "admin": False},
            "used_by": [],
        }
    ]
    assert off.status_code == 403 and "not in use" in off.json()["detail"]
    mine = next(llm for llm in switched if llm["id"] == LLM)
    assert mine["in_use"] and mine["roles"] == {"analyst": True, "modeller": True, "admin": True}
    assert by_analyst.status_code == 403
    assert answered.status_code == 200
    answer = answered.json()
    assert answer["text"] and answer["tokens_in"] > 0 and 0 < answer["tokens_out"] <= 8
    assert {f["key"]: f["value"] for f in stats["figures"]} == {"llms": 2, "in_use": 1}
    assert (usage["tokens_in"], usage["tokens_out"]) == (answer["tokens_in"], answer["tokens_out"])
    assert usage["by_llm"] == [{"name": LLM, "calls": answer["tokens_in"] + answer["tokens_out"]}]
    assert usage["refused"] == 1  # the call before it was switched on


def test_roles_per_llm_and_a_default_per_job_take_only_an_llm_in_use(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    connection = _add(client, admin, "openai-compatible", f"{OLLAMA}/v1")
    connection_id = connection.rsplit("/", 1)[1]
    pick = {"assistant": {"connection_id": connection_id, "llm": LLM}}

    not_in_use = client.put("/api/llm-defaults", json=pick, headers=admin)
    unknown = client.patch(f"{connection}/llms", json={"llms": {"nosuch": {"in_use": True}}}, headers=admin)
    client.patch(f"{connection}/llms", json={"llms": {LLM: {"in_use": True, "roles": ["admin"]}}}, headers=admin)
    by_analyst = client.post(f"{connection}/generate", json=ASK, headers=analyst)
    by_admin = client.post(f"{connection}/generate", json=ASK, headers=admin)
    picked = client.put("/api/llm-defaults", json=pick, headers=admin).json()["defaults"]
    choices = client.get("/api/llm-defaults", headers=analyst).json()["choices"]
    used_by = next(llm["used_by"] for llm in client.get(f"{connection}/llms", headers=admin).json() if llm["id"] == LLM)
    theirs = client.get("/api/llm-defaults", headers=analyst).json()["defaults"]
    ollama = _add(client, admin, "ollama", OLLAMA)
    ollama_id = ollama.rsplit("/", 1)[1]
    no_tools = client.patch(f"{ollama}/llms", json={"llms": {NO_TOOLS: {"in_use": True}}}, headers=admin)
    refused = client.put(
        "/api/llm-defaults", json={"assistant": {"connection_id": ollama_id, "llm": NO_TOOLS}}, headers=analyst
    )
    for_drafts = client.put(
        "/api/llm-defaults", json={"draft_models": {"connection_id": ollama_id, "llm": NO_TOOLS}}, headers=analyst
    )
    client.patch(f"{connection}/llms", json={"llms": {LLM: {"in_use": False}}}, headers=admin)
    after_off = client.get("/api/llm-defaults", headers=admin).json()["defaults"]

    assert not_in_use.status_code == 422 and unknown.status_code == 422
    assert (by_analyst.status_code, by_admin.status_code) == (403, 200)
    assert picked["assistant"] == {"connection_id": connection_id, "connection": "openai-compatible", "llm": LLM}
    assert picked["draft_models"] is None
    assert choices == [{"connection_id": connection_id, "connection": "openai-compatible", "llm": LLM}]
    assert theirs["assistant"] is None  # a default is the person's own
    assert no_tools.status_code == 200 and refused.status_code == 422 and "no tools" in refused.json()["detail"]
    assert for_drafts.status_code == 200 and for_drafts.json()["defaults"]["draft_models"]["llm"] == NO_TOOLS
    assert used_by == ["assistant"]
    assert after_off["assistant"] is None  # switching an LLM off clears the defaults it held


COUNT = ToolSpec(
    name="count_airports",
    description="How many airports a country has.",
    input_schema={
        "type": "object",
        "properties": {"country": {"type": "string", "description": "The country's name"}},
        "required": ["country"],
    },
)
ASKED = [
    Message(role="system", text="Answer only by calling count_airports, then say the number it returns."),
    Message(role="user", text="How many airports does Ireland have?"),
]


def _in_use(kind: str, config: dict[str, str]) -> Guarded:
    """A provider through the guard, as an analyst, with ``LLM`` switched on for every role."""
    provider = connector_registry.get(kind).connector().from_values(config)
    return Guarded(provider, Access(kind, None, Role.ANALYST, {LLM: {"in_use": True, "roles": ["analyst"]}}))


@pytest.mark.parametrize(("kind", "url"), [("ollama", OLLAMA), ("openai-compatible", f"{OLLAMA}/v1")])
def test_a_tool_call_round_trips_through_the_guard(kind: str, url: str) -> None:
    provider = _in_use(kind, {"url": url})

    # A 0.5B LLM samples: now and then it answers without the tool. The round trip is what is under test.
    for _ in range(3):
        asked = asyncio.run(provider.converse(LLM, ASKED, [COUNT], 128))
        if asked.tool_calls:
            break
    call = asked.tool_calls[0] if asked.tool_calls else None
    answered = asyncio.run(
        provider.converse(
            LLM,
            [
                *ASKED,
                Message(role="assistant", text=asked.text, tool_calls=asked.tool_calls),
                *(Message(role="tool", tool_call_id=c.id, text="47") for c in asked.tool_calls),
            ],
            [COUNT],
            128,
        )
    )

    assert asked.stop == "tool_calls" and call is not None
    assert call.name == "count_airports" and "ireland" in str(call.arguments.get("country", "")).lower()
    assert asked.tokens_in > 0
    assert answered.stop == "end" and not answered.tool_calls and "47" in answered.text


def test_tools_are_refused_on_an_llm_that_takes_none_before_anything_is_sent() -> None:
    provider = _in_use("claude-agent-sdk", {"api_key": "not-a-key"})  # never reaches Anthropic

    with pytest.raises(LlmTakesNoTools, match="takes no tools"):
        asyncio.run(provider.converse(LLM, ASKED, [COUNT], 64))


@pytest.mark.parametrize("kind", ["anthropic", "claude-agent-sdk"])
def test_the_anthropic_kinds_need_a_key_and_answer_with_one(kind: str) -> None:
    connector = connector_registry.get(kind).connector()
    with pytest.raises(ValidationError, match="api_key"):
        connector.from_values({})
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("ANTHROPIC_API_KEY is not set")

    provider = connector.from_values({"api_key": key})
    offered = asyncio.run(provider.llms())
    answer = asyncio.run(provider.generate("claude-haiku-5-5", [Message(role="user", text="Say hi.")], 64))
    assert any(llm.id == "claude-haiku-5-5" and llm.tools == (kind == "anthropic") for llm in offered)
    assert answer.text and answer.tokens_in > 0 and answer.tokens_out > 0


def _event(kind: str, data: dict) -> bytes:
    return f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n".encode()


ANSWER = [
    _event(
        "message_start",
        {
            "message": {
                "id": "msg_stub",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [],
                "stop_reason": None,
                "usage": {"input_tokens": 9, "output_tokens": 0},
            }
        },
    ),
    _event("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
    _event("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "Hi there."}}),
    _event("content_block_stop", {"index": 0}),
    _event("message_delta", {"delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}}),
    _event("message_stop", {}),
]


@pytest.fixture
def anthropic_stub(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict]]:
    """A local stand-in for the Anthropic API that answers "Hi there." and keeps every request the CLI sends."""
    sent: list[dict] = []

    class Stub(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            sent.append(json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}"))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"".join(ANSWER))

        def log_message(self, *_: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    yield sent
    server.shutdown()


def test_claude_agent_sdk_sends_only_the_conversation_in_one_call(anthropic_stub: list[dict]) -> None:
    provider = connector_registry.get("claude-agent-sdk").connector().from_values({"api_key": "not-a-key"})

    answer = asyncio.run(provider.generate("claude-haiku-5-5", [Message(role="user", text="Say hi.")], 64))
    sent = json.dumps(anthropic_stub)

    assert answer.text == "Hi there." and answer.tokens_out == 3
    assert len(anthropic_stub) == 1  # no session-title call beside the answer
    assert "auto-memory" not in sent and str(Path.cwd()) not in sent  # no Claude Code memory, no path of the host


def test_claude_agent_sdk_answers_on_a_setup_token() -> None:
    token = os.environ.get("INVANA_TEST_CLAUDE_SETUP_TOKEN")
    if not token:
        pytest.skip("INVANA_TEST_CLAUDE_SETUP_TOKEN is not set")
    provider = (
        connector_registry.get("claude-agent-sdk")
        .connector()
        .from_values({"credential": "setup_token", "api_key": token})
    )

    llm = next(llm.id for llm in asyncio.run(provider.llms()) if "haiku" in llm.id)
    answer = asyncio.run(provider.generate(llm, [Message(role="user", text="Say hi.")], 64))

    assert answer.text and answer.tokens_out > 0


@pytest.mark.parametrize(
    ("kind", "url", "key"),
    [
        ("lmstudio", os.environ.get("INVANA_TEST_LMSTUDIO_URL"), os.environ.get("INVANA_TEST_LMSTUDIO_TOKEN")),
        (
            "ollama",
            "https://ollama.com" if os.environ.get("OLLAMA_API_KEY") else None,
            os.environ.get("OLLAMA_API_KEY"),
        ),
    ],
    ids=["lmstudio", "ollama-cloud"],
)
def test_lm_studio_and_ollama_cloud_list_their_llms_and_answer(kind: str, url: str | None, key: str | None) -> None:
    if not url:
        pytest.skip(f"no {kind} server to reach")
    provider = connector_registry.get(kind).connector().from_values({"url": url, "api_key": key})
    offered = asyncio.run(provider.llms())
    assert offered and all(llm.context_tokens for llm in offered)
    pick = next((llm for llm in offered if llm.loaded), offered[0])  # a loaded LLM answers without loading one
    answer = asyncio.run(provider.generate(pick.id, [Message(role="user", text="Say hi.")], 512))
    assert answer.tokens_in > 0 and answer.tokens_out > 0  # a reasoning LLM may spend a short limit thinking
