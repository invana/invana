"""The user functions an extension builds on: a scoped list, each person's usage, and switching off through the
hooks."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import User
from invana.backend.access.identity.users import change_user, list_users
from invana.backend.access.record.recorder import UsageDaily
from invana.backend.access.record.usage import usage_by_user
from tests.api.refusing_package import KeepEveryone, Refuse
from tests.api.test_auth import _bearer, _sign_in
from tests.conftest import Account

NEO4J = {"uri": "bolt://localhost:1", "username": "neo4j", "password": "x"}  # saved, never contacted


def test_usage_counts_each_persons_calls_over_the_window_and_only_theirs(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    add_user("grace")
    ada = _bearer(_sign_in(client, add_user("ada")))
    add_user("bob")
    made = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=ada)
    today = datetime.now(UTC).date()

    async def seed() -> None:
        state = client.app.state
        async with state.database.session() as session:
            ids = {u.username: u.id for u in await session.scalars(select(User))}
            rows = (  # (person, days ago, tool, calls, refused, failed, tokens in, tokens out)
                ("ada", 0, "read_schema", 5, 1, 2, 10, 20),
                ("ada", 3, "generate", 4, 0, 1, 100, 200),
                ("ada", 40, "read_schema", 99, 9, 9, 999, 999),  # past the window
                ("grace", 0, "read_schema", 7, 0, 0, 0, 0),
            )
            for who, ago, tool, calls, refused, failed, tokens_in, tokens_out in rows:
                session.add(
                    UsageDaily(
                        day=today - timedelta(days=ago),
                        connection_id=made.json()["id"],
                        tool=tool,
                        user_id=ids[who],
                        calls=calls,
                        refused=refused,
                        failed=failed,
                        duration_buckets=[0] * 15,
                        tokens_in=tokens_in,
                        tokens_out=tokens_out,
                    )
                )

    async def usage(days: int) -> dict[str, dict[str, int]]:
        async with client.app.state.database.session() as session:
            ids = {u.username: u.id for u in await session.scalars(select(User))}
            found = await usage_by_user(session, ids.values(), days=days)
            return {name: vars(found[i]) for name, i in ids.items()}

    client.portal.call(seed)
    by_name, short = client.portal.call(usage, 30), client.portal.call(usage, 2)

    assert by_name["ada"] == {"days": 30, "calls": 9, "refused": 1, "failed": 3, "tokens_in": 110, "tokens_out": 220}
    assert by_name["grace"]["calls"] == 7
    assert by_name["bob"] == {"days": 30, "calls": 0, "refused": 0, "failed": 0, "tokens_in": 0, "tokens_out": 0}
    assert short["ada"]["calls"] == 5  # 3 days ago is outside 2 days


def test_the_list_keeps_or_leaves_out_the_ids_given_and_switching_off_asks_the_hooks(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    for name in ("ada", "bob", "grace"):
        add_user(name)

    async def run() -> tuple[list[str], int, int, dict[str, object], bool]:
        async with client.app.state.database.session() as session:
            ids = {u.username: u.id for u in await session.scalars(select(User))}
            kept, total = await list_users(session, user_ids=[ids["ada"], ids["bob"]], exclude_ids=[ids["bob"]])
            _, none = await list_users(session, user_ids=[])
            with pytest.raises(KeepEveryone):
                await change_user(session, ids["ada"], is_active=False, hooks=Refuse())
            bob, _, after = await change_user(session, ids["bob"], is_active=False)
            ada = await session.get(User, ids["ada"])
            return (
                [u.username for u in kept],
                total,
                none,
                after,
                ada is not None and ada.is_active and not bob.is_active,
            )

    kept, total, none, after, held = client.portal.call(run)

    assert (kept, total, none) == (["ada"], 1, 0)
    assert after == {"is_active": False} and held
