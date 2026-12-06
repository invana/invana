"""The tool registry: a package's tools load through ``invana.tools`` after Invana's; a name taken twice fails; an
agent is offered its skills' tools."""

import sys
import uuid
from collections.abc import Callable, Iterator
from importlib.metadata import EntryPoint

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.tools import registry
from invana.backend.core.errors import ValidationFailed
from tests.conftest import Account


def _entry(module: str) -> EntryPoint:
    return EntryPoint(name=module.rsplit(".", 1)[1], value=module, group=registry.ENTRY_POINTS)


@pytest.fixture
def clean_registry() -> Iterator[None]:
    """Leave the registry as Invana's own tools made it: its tools, skills, kinds, built-ins and who owns each."""
    held = [registry.REGISTRY, registry.SKILLS, registry.KINDS, registry.BUILTINS, registry.OWNERS]
    kept = [dict(h) for h in held]
    yield
    for h, k in zip(held, kept, strict=True):
        h.clear()
        h.update(k)


@pytest.mark.usefixtures("clean_registry")
def test_a_package_tool_loads_through_the_entry_point_and_is_offered_and_called(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    add_user("grace")
    state = client.app.state  # type: ignore[attr-defined]

    registry.load_packages([_entry("tests.backend.ai.package_tools")])

    async def as_grace() -> tuple[str, str]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
        principal = Principal(user.id, user.username, "access_token")
        run = registry.ToolRun(
            state.database, state.connector_pool, principal, state.settings, None, skills=frozenset({"test.notes"})
        )
        echoed = (await registry.call(run, "echo_note", {"text": "hello"})).text
        try:
            await registry.call(run, "echo_note", {})
        except ValidationFailed as error:
            return echoed, error.detail
        return echoed, ""

    echoed, refused = client.portal.call(as_grace)

    assert registry.REGISTRY["echo_note"].skill.name == "test.notes"
    assert echoed == "hello"
    assert refused == "echo_note does not fit: text: Field required"


@pytest.mark.usefixtures("clean_registry")
def test_a_tool_name_claimed_twice_fails_the_start_naming_both_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(sys.modules, "tests.backend.ai.package_tools", raising=False)  # registers afresh

    with pytest.raises(registry.ToolNameTaken) as invanas:
        registry.load_packages([_entry("tests.backend.ai.taken_name")])
    with pytest.raises(registry.ToolNameTaken) as two_packages:
        registry.load_packages([_entry("tests.backend.ai.package_tools"), _entry("tests.backend.ai.other_notes")])

    assert str(invanas.value) == (
        "Two tools are named read_model: invana holds it and tests.backend.ai.taken_name claims it again."
    )
    assert str(two_packages.value) == (
        "Two tools are named echo_note: tests.backend.ai.package_tools holds it and tests.backend.ai.other_notes "
        "claims it again."
    )


def _offered(key: str) -> dict[str, dict]:
    """The tools the built-in ``key`` is offered, with their schemas, on a session in a Graph or on none."""
    built = registry.BUILTINS[key]
    run = registry.ToolRun(
        None,  # type: ignore[arg-type] — offering reads nothing
        None,  # type: ignore[arg-type]
        Principal(uuid.uuid4(), "grace", "access_token"),
        None,  # type: ignore[arg-type]
        None,
        uuid.uuid4() if built.graph else None,
        skills=frozenset(s.name for s in built.skills),
    )
    return {name: spec.input_schema for name, spec in registry.offered(run).items()}


def test_each_built_in_is_offered_its_skills_tools_and_a_graph_tool_takes_graph_on_no_graph() -> None:
    explore, model, access = _offered("explore"), _offered("model"), _offered("access")

    assert "create_board" in explore and "create_board" not in model
    assert "list_policies" in access and "list_policies" not in explore
    assert "graph" not in explore["find_records"]["properties"]  # the session's Graph
    assert access["find_records"]["required"][0] == "graph"  # an Access session has none
    details = {t.name: t for s in registry.list_skills() for t in s.tools}
    assert (details["create_board"].verb, details["find_records"].verb) == ("write", "read")
    assert details["find_records"].description == registry.REGISTRY["find_records"].description
