"""What Events says a step carried: the fields its filter can name, and the tools kept beside an LLM's text.

Runs against the test Postgres; no graph database.
"""

import asyncio
import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.errors import Leak
from invana.backend.policies.gateway import Gateway
from invana.backend.policies.models import Level, StepKind, StepState
from tests.api.test_connections import _bearer
from tests.conftest import Account


def _run(client: TestClient, settings: Settings, me: dict[str, str], steps: Callable) -> None:
    """Run ``steps`` with a gateway of ``me``, with no agent."""
    user = uuid.UUID(client.get("/api/auth/me", headers=me).json()["id"])

    async def go() -> None:
        database = Database(settings)
        key = settings.encryption_key
        try:
            await steps(Gateway(database, SecretBox(key), key, user_id=user, agent_id=None, graph=None))
        finally:
            await database.dispose()

    asyncio.run(go())


def test_the_field_filter_names_every_field_of_my_steps_and_no_one_elses(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me, ada = _bearer(client, add_user("grace")), _bearer(client, add_user("ada"))
    carried = {f"Law.Case.f{n:02}": Level.READABLE for n in range(12)}

    async def query(gate: Gateway) -> None:
        step = await gate.open(StepKind.QUERY, None, "find_records", sent="Law.Case")
        await gate.settle(step, StepState.SENT, rows=1, values=carried)

    _run(client, settings, me, query)

    assert client.get("/api/activity/events/fields", headers=me).json() == sorted(carried)
    assert client.get("/api/activity/events/fields", params={"kind": "llm"}, headers=me).json() == []
    assert client.get("/api/activity/events/fields", headers=ada).json() == []


def test_a_value_in_the_text_is_a_leak_and_the_same_word_in_a_tools_description_is_not(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))

    async def steps(gate: Gateway) -> None:
        gate.stand_ins.token("Law.Case.state", "open")
        await gate.open(StepKind.LLM, None, "llm", sent="Hello", beside="Lists every open case.")
        with pytest.raises(Leak):
            await gate.open(StepKind.LLM, None, "llm", sent="It is open")

    _run(client, settings, me, steps)
    refused, sent = client.get("/api/activity/events", headers=me).json()["events"]
    detail = client.get(f"/api/activity/events/{sent['id']}", headers=me).json()

    assert (refused["refusal"], sent["refusal"]) == ("access.leak", None)
    assert detail["sent"] == "Hello\nLists every open case."
