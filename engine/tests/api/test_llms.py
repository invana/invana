"""LLM providers: an LLM is switched on per role, answers through the guard, and its tokens are counted.

Runs against ``ollama-test`` from the compose ``test`` profile (``qwen2.5:0.5b``),
through both the ``ollama`` kind and the ``openai-compatible`` kind on its
``/v1``. The Anthropic kinds reach the real API only when ``ANTHROPIC_API_KEY``
is set.
"""

import asyncio
import os
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from invana.backend.access.roles import Role
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.llm.base import Message
from tests.api.test_connections import _bearer
from tests.conftest import Account

OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
LLM = "qwen2.5:0.5b"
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
    off = client.post(f"{connection}/generate", json=ASK, headers=analyst)
    switched = client.patch(f"{connection}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin).json()
    by_analyst = client.patch(f"{connection}/llms", json={"llms": {LLM: None}}, headers=analyst)
    answered = client.post(f"{connection}/generate", json=ASK, headers=analyst)
    stats = client.get(f"{connection}/stats", headers=admin).json()
    usage = client.get(f"{connection}/usage", headers=admin).json()

    assert [{k: v for k, v in llm.items() if k != "loaded"} for llm in listed] == [
        {
            "id": LLM,
            "title": LLM,
            "context_tokens": 32768,
            "retired": False,
            "in_use": False,
            "roles": {"analyst": False, "modeller": False, "admin": False},
            "used_by": [],
        }
    ]
    assert off.status_code == 403 and "not in use" in off.json()["detail"]
    assert switched[0]["in_use"] and switched[0]["roles"] == {"analyst": True, "modeller": True, "admin": True}
    assert by_analyst.status_code == 403
    assert answered.status_code == 200
    answer = answered.json()
    assert answer["text"] and answer["tokens_in"] > 0 and 0 < answer["tokens_out"] <= 8
    assert {f["key"]: f["value"] for f in stats["figures"]} == {"llms": 1, "in_use": 1}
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
    pick = {"answer_questions": {"connection_id": connection_id, "llm": LLM}}

    not_in_use = client.put("/api/llm-defaults", json=pick, headers=admin)
    unknown = client.patch(f"{connection}/llms", json={"llms": {"nosuch": {"in_use": True}}}, headers=admin)
    client.patch(f"{connection}/llms", json={"llms": {LLM: {"in_use": True, "roles": ["admin"]}}}, headers=admin)
    by_analyst = client.post(f"{connection}/generate", json=ASK, headers=analyst)
    by_admin = client.post(f"{connection}/generate", json=ASK, headers=admin)
    picked = client.put("/api/llm-defaults", json=pick, headers=admin).json()["defaults"]
    choices = client.get("/api/llm-defaults", headers=analyst).json()["choices"]
    used_by = client.get(f"{connection}/llms", headers=admin).json()[0]["used_by"]
    client.patch(f"{connection}/llms", json={"llms": {LLM: {"in_use": False}}}, headers=admin)
    after_off = client.get("/api/llm-defaults", headers=analyst).json()["defaults"]

    assert not_in_use.status_code == 422 and unknown.status_code == 422
    assert (by_analyst.status_code, by_admin.status_code) == (403, 200)
    assert picked["answer_questions"] == {"connection_id": connection_id, "connection": "openai-compatible", "llm": LLM}
    assert picked["draft_models"] is None
    assert choices == [{"connection_id": connection_id, "connection": "openai-compatible", "llm": LLM}]
    assert used_by == ["answer_questions"]
    assert after_off["answer_questions"] is None  # switching an LLM off clears the defaults it held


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
    assert any(llm.id == "claude-haiku-5-5" for llm in offered)
    assert answer.text and answer.tokens_in > 0 and answer.tokens_out > 0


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
