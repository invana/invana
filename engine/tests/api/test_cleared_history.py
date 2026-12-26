"""A cleared turn is not part of what the LLM is sent, so the conversation takes a new question.

Runs against ``neo4j`` with the Air Graph and the stand-in LLM of ``test_board_session``.
"""

import json
import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.core.secrets import SecretBox
from invana.backend.policies.models import RunStep, StepText
from tests.api.test_assistant import airports  # noqa: F401 — the fixture
from tests.api.test_board_session import _asked, _asking
from tests.api.test_tool_modes import _stream, ollama  # noqa: F401 — the fixture
from tests.conftest import Account


@pytest.mark.usefixtures("airports")
def test_the_next_question_after_a_boards_conversation_is_deleted_sends_no_cleared_turn(
    client: TestClient,
    add_user: Callable[..., Account],
    ollama: str,  # noqa: F811 — the fixture
) -> None:
    _, headers, _, board, session = _asking(client, add_user, ollama)
    first = _asked(client, headers, session, board)
    answered = _stream(client, f"/api/assistant/requests/{first['id']}/approve", headers, {"scope": "once"})
    deleted = client.delete(f"/api/assistant/sessions/{session}", headers=headers)

    _asked(client, headers, session, board)

    async def sent() -> list[dict]:
        async with client.app.state.database.session() as s:
            text = await s.scalar(
                select(StepText.text)
                .join(RunStep, RunStep.id == StepText.step_id)
                .where(RunStep.session_id == uuid.UUID(session), RunStep.turn_n == 2, RunStep.kind == "llm")
            )
            return json.loads(SecretBox(client.app.state.settings.encryption_key).decrypt(text)["text"])

    messages = client.portal.call(sent)

    assert (answered["done"][0]["state"], deleted.status_code) == ("answered", 204)
    assert [m["role"] for m in messages] == ["system", "user"]  # the rules and the new question, nothing before it
    assert messages[1]["text"].endswith("Which airports?")
