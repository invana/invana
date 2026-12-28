"""Raising a cap: what a raise from Check access would open, who gains from it and who does not and why, and the save
that is refused when that list has changed.

Runs against ``s3`` (RustFS) and ``ollama`` from the e2e databases and the test Postgres; the refusals are real steps
through the gateway, and the Graph's model is published without its graph database.
"""

import uuid
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.sessions import Session
from invana.backend.ai.tools import files, registry
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.sources.datasets import files as file_stores
from invana.backend.core.config import Settings
from invana.backend.core.errors import InvanaError
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.gateway import Gateway
from invana.backend.policies.models import RunStep, StepKind, StepState
from tests.api.test_connections import _bearer
from tests.api.test_file_steps import OLLAMA, STORE
from tests.api.test_model_health import _airroutes
from tests.conftest import Account

LLM = "qwen2.5:0.5b"
BUCKET = "raised-files"
SHEETS = "cases/**/sheet.md"  # 5 files, 2 of them this year's
FILES = [
    *(f"cases/2026/{n}/sheet.md" for n in ("014", "015")),
    *(f"cases/2025/{n}/sheet.md" for n in ("090", "091", "092")),
    "cases/2026/014/notes.md",
    "cases/sealed/b.md",
    "drafts/summaries/a.md",
]


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    s3 = boto3.client(
        "s3",
        endpoint_url=STORE["endpoint_url"],
        aws_access_key_id=STORE["access_key_id"],
        aws_secret_access_key=STORE["secret_access_key"],
        region_name="us-east-1",
    )
    s3.create_bucket(Bucket=BUCKET)
    for key in FILES:
        s3.put_object(Bucket=BUCKET, Key=key, Body=b"text")
    yield
    for found in s3.list_objects_v2(Bucket=BUCKET).get("Contents", []):
        s3.delete_object(Bucket=BUCKET, Key=found["Key"])
    s3.delete_bucket(Bucket=BUCKET)


type Act = Callable[[registry.ToolRun], Awaitable[Any]]


class Desk:
    """One person's store, LLM providers, servers, agents and policies, by name, and the runs of those agents."""

    def __init__(self, client: TestClient, owner: dict[str, str]) -> None:
        self.client, self.owner = client, owner
        self.ids: dict[str, str] = {}
        config = {"bucket": BUCKET} | {k: v for k, v in STORE.items() if k not in ("bucket", "prefix")}
        self.connection("store", "s3", config)

    def post(self, url: str, body: dict[str, Any]) -> dict[str, Any]:
        answer = self.client.post(url, json=body, headers=self.owner)
        assert answer.is_success, answer.text
        return answer.json()

    def get(self, url: str, **params: str) -> Any:
        return self.client.get(url, params=params, headers=self.owner).json()

    def connection(self, name: str, kind: str, config: dict[str, Any]) -> None:
        self.ids[name] = self.post("/api/connections", {"name": name, "kind": kind, "config": config})["id"]

    def llm(self, *names: str) -> None:
        for name in names:
            self.connection(name, "ollama", {"url": OLLAMA})
            self.switch(name, on=True)

    def switch(self, name: str, *, on: bool) -> None:
        body = {"llms": {LLM: {"in_use": on}}}
        self.client.patch(f"/api/connections/{self.ids[name]}/llms", json=body, headers=self.owner)

    def server(self, *names: str) -> None:
        for name in names:
            self.connection(name, "webhook", {"url": "https://example.com/hook"})

    def paths(self, paths: dict[str, str]) -> list[dict[str, str]]:
        return [{"connection_id": self.ids["store"], "path": p, "access": a} for p, a in paths.items()]

    def tabs(self, name: str, paths: dict[str, str] | None = None, **tabs: Any) -> dict[str, Any]:
        calls = [{"connection_id": self.ids[s], "tool": "send", "mode": "allow"} for s in tabs.pop("calls", ())]
        return {"name": name, "paths": self.paths(paths or {}), "tools": calls, **tabs}

    def agent(self, name: str, llm: str, job: dict[str, Any] | None = None, fallback: str | None = None) -> None:
        self.ids[name] = self.post("/api/agents", self._agent(name, llm, fallback))["id"]
        if job is not None:
            policy = self.post("/api/policies", job)["id"]
            self.ids[job["name"]] = policy
            self.post(f"/api/policies/{policy}/attachments", {"agent_id": self.ids[name]})

    def _agent(self, name: str, llm: str, fallback: str | None = None) -> dict[str, Any]:
        spare = {"fallback_connection_id": self.ids[fallback], "fallback_llm": LLM} if fallback else {}
        return {"name": name, "connection_id": self.ids[llm], "llm": LLM, **spare}

    def move(self, name: str, llm: str) -> None:
        answer = self.client.put(f"/api/agents/{self.ids[name]}", json=self._agent(name, llm), headers=self.owner)
        assert answer.is_success, answer.text

    def cap(self, tabs: dict[str, Any], *on: str) -> None:
        self.ids[tabs["name"]] = policy = self.post("/api/policies", tabs)["id"]
        for name in on:
            self.post(f"/api/policies/{policy}/attachments", {"connection_id": self.ids[name]})

    def save(self, tabs: dict[str, Any], **params: str) -> Any:
        """Save the policy named in ``tabs`` with them."""
        policy = self.ids[tabs["name"]]
        return self.client.put(f"/api/policies/{policy}", json=tabs, params=params, headers=self.owner)

    def run(self, agent: str, llm: str, act: Act) -> Any:
        """``act`` in a new conversation of ``agent`` on ``llm``, after its first LLM step."""
        state = self.client.app.state  # type: ignore[attr-defined]

        async def go() -> Any:
            async with state.database.session() as session:
                user = await session.scalar(select(User).where(User.username == "grace"))
                graph = await session.scalar(select(Graph).where(Graph.owner_id == user.id))
                on = await session.get(Connection, uuid.UUID(self.ids[llm]))
                talk = Session(
                    user_id=user.id,
                    graph_id=graph.id if graph else None,
                    connection_id=on.id,
                    llm=LLM,
                    title="Run",
                    agent_id=uuid.UUID(self.ids[agent]),
                )
                session.add(talk)
                await session.flush()
            principal = Principal(user.id, user.username, "access_token")
            key = state.settings.encryption_key
            gate = Gateway(
                state.database,
                SecretBox(key),
                key,
                user_id=user.id,
                agent_id=talk.agent_id,
                graph=graph,
                session_id=talk.id,
            )
            await gate.begin()
            await gate.settle(await gate.open(StepKind.LLM, on, LLM), StepState.SENT)
            reach = await gate.reach(on)
            pool = state.connector_pool
            return await act(
                registry.ToolRun(
                    state.database,
                    pool,
                    principal,
                    state.settings,
                    None,
                    graph_id=graph.id if graph else None,
                    session_id=talk.id,
                    reach=reach,
                    gate=gate,
                    destination=on,
                    stores=await files.stores(pool, principal, None, reach),
                    skills=frozenset(registry.SKILLS),
                )
            )

        return self.client.portal.call(go)

    def tries(self, agent: str, llm: str, tool: str, **args: Any) -> str:
        """What ``agent`` is answered when its run calls ``tool``: ``ok``, or the refusal's code."""

        async def act(run: registry.ToolRun) -> str:
            try:
                await registry.call(run, tool, args)
            except InvanaError as error:
                return error.code
            return "ok"

        return self.run(agent, llm, act)

    def reads(self, agent: str, llm: str, path: str) -> str:
        return self.tries(agent, llm, "read_file", store="store", path=path)

    def raise_(self, agent: str, llm: str) -> dict[str, Any]:
        """What Check access would raise: its fields, and its paths without their store."""
        found = self.get("/api/policies/check", agent=self.ids[agent], destination=self.ids[llm])["raise"]
        fields = {f["target"]: f["level"] for f in found["fields"]}
        return {"fields": fields} | {k: [p["path"] for p in found[k]] for k in ("paths", "closed")}

    def full_raise(self, agent: str, llm: str) -> dict[str, Any]:
        return self.get("/api/policies/check", agent=self.ids[agent], destination=self.ids[llm])["raise"]

    def impact(self, tabs: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/policies/{self.ids[tabs['name']]}/impact", tabs)

    def gains(self, tabs: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
        return {(g["agent"], g["destination"]): g for g in self.impact(tabs)["gains"]}


@pytest.fixture
def desk(bucket: None, client: TestClient, add_user: Callable[..., Account]) -> Desk:
    """``Cloud safe`` caps the LLM ``cloud`` and two servers, and reads nothing yet; ``Summariser`` needs the sheets."""
    desk = Desk(client, _bearer(client, add_user("grace")))
    desk.llm("cloud", "home")
    desk.server("chat", "search")
    desk.cap(desk.tabs("Cloud safe", {SHEETS: "none"}), "cloud", "chat", "search")
    desk.agent("Summariser", "cloud", desk.tabs("Summaries", {SHEETS: "read"}))
    return desk


RAISED = {SHEETS: "read"}


def counted(gain: dict[str, Any]) -> list[tuple[str, str, int | None]]:
    return [(p["path"], p["job_path"], p["files"]) for p in gain["paths"]]


def why(gain: dict[str, Any]) -> list[tuple[str | None, str, str | None, str | None]]:
    return [(h["target"], h["by"], h["policy"], h["level"]) for h in gain["held"]]


def test_the_list_names_every_agent_what_it_gains_and_why_one_gains_nothing(desk: Desk) -> None:
    desk.agent("Assistant", "cloud", desk.tabs("Analysts", {"cases/**": "read"}, calls=["chat", "search"]))
    desk.agent("Digest", "cloud", desk.tabs("This year", {"cases/2026/**": "read"}))
    desk.agent("Old digest", "cloud", desk.tabs("Long ago", {"cases/2019/**": "read"}))
    desk.agent("Reminder", "cloud", desk.tabs("Reminders", calls=["chat"]))
    desk.agent("Drafter", "cloud", desk.tabs("Drafts", {"drafts/**": "read_write"}))
    desk.agent("New one", "cloud")

    gains = desk.gains(desk.tabs("Cloud safe", RAISED))

    assert {k: counted(g) for k, g in gains.items() if g["paths"]} == {
        ("Assistant", "cloud"): [(SHEETS, "cases/**", 5)],
        ("Assistant", "chat"): [(SHEETS, "cases/**", 5)],
        ("Assistant", "search"): [(SHEETS, "cases/**", 5)],
        ("Digest", "cloud"): [(SHEETS, "cases/2026/**", 2)],
        ("Old digest", "cloud"): [(SHEETS, "cases/2019/**", 0)],  # counted, and there are none
        ("Summariser", "cloud"): [(SHEETS, SHEETS, 5)],
    }
    assert {k: why(g) for k, g in gains.items() if not g["paths"]} == {
        ("Reminder", "cloud"): [(None, "job", "Reminders", "none")],
        ("Reminder", "chat"): [(None, "job", "Reminders", "none")],
        ("Drafter", "cloud"): [(SHEETS, "job", "Drafts", "none")],
        ("New one", "cloud"): [(None, "no_job", None, None)],
    }
    assert {(g["sends"], g["by_job"]) for g in gains.values()} == {("always", False)}
    assert {g["kind"] for (_, to), g in gains.items() if to != "cloud"} == {"mcp"}


def test_a_count_leaves_out_what_was_read_before_and_says_when_it_is_partial_or_failed(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk.agent("Old digest", "cloud", desk.tabs("Long ago", {"cases/2019/**": "read"}))
    raised = desk.tabs("Cloud safe", RAISED | {"cases/2026/**": "read"})
    seen = desk.impact(raised)["seen"]
    monkeypatch.setattr(file_stores, "MAX_FILES", 4)  # the store holds more than are listed
    partial = desk.impact(raised)
    monkeypatch.setattr(file_stores, "MAX_FILES", 1_000)

    assert desk.save(desk.tabs("Cloud safe", {"cases/2026/**": "read"})).is_success
    later = desk.gains(desk.tabs("Cloud safe", RAISED | {"cases/2026/**": "read"}))
    config = {"config": {"bucket": "no-such-bucket"}}
    broken = desk.client.patch(f"/api/connections/{desk.ids['store']}", json=config, headers=desk.owner)
    failed = desk.impact(raised)
    saved = desk.save(raised, seen=failed["seen"])

    assert counted(later["Summariser", "cloud"]) == [(SHEETS, SHEETS, 3)]  # without the 2 it could read already
    rows = {g["agent"]: g["paths"][0] for g in partial["gains"]}
    assert rows["Old digest"]["files"] == 0 and rows["Old digest"]["more_files"] is True  # gained all the same
    assert partial["seen"] == seen  # a count is not who gains
    assert broken.is_success, broken.text
    assert {g["agent"]: [p["files"] for p in g["paths"]] for g in failed["gains"]} == {
        "Old digest": [None],
        "Summariser": [None],
    }
    assert saved.is_success, saved.text  # a count that failed does not stop the raise


def test_a_listed_agent_says_when_it_only_falls_back_or_only_an_earlier_conversation_sends_there(desk: Desk) -> None:
    desk.agent("Assistant", "home", desk.tabs("Analysts", {"cases/**": "read"}, calls=["chat"]), fallback="cloud")
    desk.agent("Digest", "cloud", desk.tabs("This year", {"cases/2026/**": "read"}))
    desk.agent("Moved", "cloud", desk.tabs("Others", {"cases/**": "read"}))

    async def nothing(_: registry.ToolRun) -> None: ...

    desk.run("Digest", "cloud", nothing)  # a conversation started before it is moved
    desk.move("Digest", "home")
    desk.move("Moved", "home")
    raised = desk.tabs("Cloud safe", RAISED)

    before = {k: g["sends"] for k, g in desk.gains(raised).items()}
    desk.switch("cloud", on=False)  # the LLM that conversation started with is off, so it can't go on
    after = {k: g["sends"] for k, g in desk.gains(raised).items()}

    assert before == {
        ("Assistant", "cloud"): "fallback",
        ("Assistant", "chat"): "always",
        ("Digest", "cloud"): "earlier",
        ("Summariser", "cloud"): "always",
    }
    assert set(before) - set(after) == {("Digest", "cloud")}


def test_a_cap_that_is_also_a_job_lists_that_agent_wherever_it_sends(desk: Desk) -> None:
    desk.cap(desk.tabs("Home cap", {"cases/**": "read"}), "home")
    desk.agent("Clerk", "home")
    desk.post(f"/api/policies/{desk.ids['Cloud safe']}/attachments", {"agent_id": desk.ids["Clerk"]})
    raised = desk.tabs("Cloud safe", RAISED)

    open_ = desk.gains(raised)["Clerk", "home"]
    assert desk.save(desk.tabs("Home cap", {"cases/**": "none"})).is_success
    shut = desk.gains(raised)["Clerk", "home"]

    assert (open_["by_job"], counted(open_)) == (True, [(SHEETS, SHEETS, 5)])
    assert (shut["by_job"], shut["paths"], why(shut)) == (True, [], [(None, "cap", "Home cap", "none")])


def test_raising_saves_only_the_list_that_was_seen(desk: Desk) -> None:
    desk.agent("Assistant", "cloud", desk.tabs("Analysts", {"cases/**": "read"}))
    desk.agent("Digest", "home", desk.tabs("This year", {"cases/2026/**": "read"}))
    raised, cap = desk.tabs("Cloud safe", RAISED), f"/api/policies/{desk.ids['Cloud safe']}"

    first = desk.impact(raised)
    desk.move("Digest", "cloud")
    joined = desk.save(raised, seen=first["seen"])
    second = desk.impact(raised)
    assert desk.save(desk.tabs("Analysts", {"cases/2025/**": "read"})).is_success  # it reads less of it now
    narrowed = desk.save(raised, seen=second["seen"])
    kept, history = desk.get(cap)["paths"], desk.get(f"{cap}/history")
    third = desk.impact(raised)
    saved = desk.save(raised, seen=third["seen"])
    again = desk.save(raised, seen=third["seen"])  # the policy itself has changed since

    assert first["raises"] is True
    assert ("Digest", "cloud") not in {(g["agent"], g["destination"]) for g in first["gains"]}
    assert ("Digest", "cloud") in {(g["agent"], g["destination"]) for g in second["gains"]}
    assert [(a.status_code, a.json()["code"]) for a in (joined, narrowed, again)] == [(409, "policy.gains_changed")] * 3
    assert [p["access"] for p in kept] == ["none"]
    assert [h["change"] for h in history] == ["attached"] * 3 + ["created"]
    assert saved.is_success and [(p["path"], p["access"]) for p in saved.json()["paths"]] == [(SHEETS, "read")]
    assert {a["name"] for a in saved.json()["attached"]} == {"cloud", "chat", "search"}  # one raise, every destination
    newest = desk.get(f"{cap}/history")[0]
    assert (newest["change"], newest["showed_more"]) == ("changed", True)


def test_a_raise_asks_for_a_fresh_sign_in_before_it_looks_at_the_list(desk: Desk) -> None:
    key = desk.post("/api/auth/api-keys", {"name": "script"})["key"]
    stale = {"Authorization": f"Bearer {key}"}
    raised, url = desk.tabs("Cloud safe", RAISED), f"/api/policies/{desk.ids['Cloud safe']}"

    fresh = desk.impact(raised)
    asked = desk.client.post(f"{url}/impact", json=raised, headers=stale).json()
    refused = desk.client.put(url, json=raised, params={"seen": "old"}, headers=stale)
    narrower = desk.impact(desk.tabs("Cloud safe"))

    assert (fresh["fresh"], asked["fresh"], asked["seen"]) == (False, True, fresh["seen"])
    assert (refused.status_code, refused.json()["code"]) == (401, "auth.reauth_required")
    assert (narrower["raises"], narrower["fresh"]) == (False, False)


def test_check_access_raises_the_jobs_path_for_a_file_or_a_folder_and_only_what_was_refused(desk: Desk) -> None:
    job = desk.tabs("Analysts", {"cases/**": "read", "drafts/summaries/**": "read_write"})
    desk.agent("Assistant", "cloud", job)
    desk.agent("Lister", "cloud", desk.tabs("Listing", {"cases/**": "read", "drafts/**": "read"}))
    desk.agent("Idle", "cloud", desk.tabs("Idling", {"cases/**": "read"}))

    refused = [
        desk.reads("Assistant", "cloud", "cases/2026/014/notes.md"),
        desk.reads("Assistant", "cloud", "drafts/summaries/a.md"),
        desk.reads("Summariser", "cloud", "cases/2026/014/sheet.md"),
        desk.tries("Lister", "cloud", "list_files", store="store", prefix="cases/2026"),
        desk.reads("Idle", "cloud", "elsewhere/a.md"),  # its own job refuses it, not the cap
    ]
    raise_ = {name: desk.raise_(name, "cloud") for name in ("Assistant", "Summariser", "Lister", "Idle")}
    gain = desk.gains(desk.tabs("Cloud safe", {"drafts/summaries/**": "read"}))["Assistant", "cloud"]

    assert refused == ["access.path", "access.path", "access.path", "ok", "access.path"]  # a list leaves them out
    assert {name: found["paths"] for name, found in raise_.items()} == {
        "Assistant": ["cases/**", "drafts/summaries/**"],
        "Summariser": [SHEETS],  # the None on that very path becomes Read
        "Lister": ["cases/**"],
        "Idle": [],
    }
    assert counted(gain) == [("drafts/summaries/**", "drafts/summaries/**", 1)]


def test_what_another_none_closes_is_named_and_stays_none(desk: Desk) -> None:
    sealed = {"cases/sealed/**": "none"}
    desk.agent("Assistant", "cloud", desk.tabs("Analysts", {"cases/**": "read"}))
    assert desk.save(desk.tabs("Cloud safe", sealed)).is_success
    for path in ("cases/2026/014/notes.md", "cases/sealed/b.md"):
        assert desk.reads("Assistant", "cloud", path) == "access.path"

    both = desk.raise_("Assistant", "cloud")
    raised = desk.tabs("Cloud safe", {"cases/**": "read"} | sealed)
    gain = desk.gains(raised)["Assistant", "cloud"]
    assert desk.save(raised, seen=desk.impact(raised)["seen"]).is_success
    opened = [desk.reads("Assistant", "cloud", p) for p in ("cases/2026/014/notes.md", "cases/sealed/b.md")]
    rest = desk.raise_("Assistant", "cloud")

    assert (both["paths"], both["closed"]) == (["cases/**"], ["cases/sealed/**"])
    assert counted(gain) == [("cases/**", "cases/**", 6)]  # every case file but the sealed one
    assert opened == ["ok", "access.path"]
    assert (rest["paths"], rest["closed"]) == ([], ["cases/sealed/**"])  # nothing left to raise


def test_a_tool_call_after_a_read_goes_through_once_its_servers_cap_reads_the_path(desk: Desk) -> None:
    desk.cap(desk.tabs("Home cap", {"cases/**": "read"}), "home")
    desk.agent("Assistant", "home", desk.tabs("Analysts", {"cases/**": "read"}, calls=["search"]))

    async def call_after_a_read(run: registry.ToolRun) -> str:
        await registry.call(run, "read_file", {"store": "store", "path": "cases/2025/090/sheet.md"})
        async with run.database.session() as session:
            server = await session.get(Connection, uuid.UUID(desk.ids["search"]))
        try:
            await run.gate.open(StepKind.TOOL, server, "send", sent="{}")
        except InvanaError as error:
            return error.code
        return "ok"

    before = desk.run("Assistant", "home", call_after_a_read)
    at_home = desk.raise_("Assistant", "home")
    raised = desk.tabs("Cloud safe", RAISED)
    gain = desk.gains(raised)["Assistant", "search"]
    assert desk.save(raised).is_success

    async def the_refusal(run: registry.ToolRun) -> tuple[str | None, str | None]:
        async with run.database.session() as session:
            step = await session.scalar(select(RunStep).where(RunStep.state == StepState.REFUSED))
            return str(step.cap_policy_id), step.refusal_detail["policy"]

    assert (before, desk.run("Assistant", "home", call_after_a_read)) == ("access.path", "ok")
    assert at_home["paths"] == []  # the server's cap refused it, not the LLM's
    assert counted(gain) == [(SHEETS, "cases/**", 5)]
    assert desk.run("Assistant", "home", the_refusal) == (desk.ids["Cloud safe"], "Cloud safe")


AIR = {"graph": "airways", "model": "AirRoutes"}


def fields(**levels: str) -> list[dict[str, str]]:
    return [{"graph": "airways", "target": f"AirRoutes.airport.{f}", "level": level} for f, level in levels.items()]


def test_only_the_fields_refused_are_raised_no_further_than_the_job_and_a_model_whole(
    desk: Desk, client: TestClient, settings: Settings
) -> None:
    _airroutes(client, settings, desk.owner, "grace")
    given = fields(code="readable", city="masked", elev="readable", desc="hidden")
    desk.agent("Reader", "cloud", desk.tabs("Reading", models=[AIR | {"default_level": "hidden"}], fields=given))
    names = desk.tabs("Names", models=[AIR | {"default_level": "metadata_only"}])
    desk.agent("Namer", "cloud", names)
    desk.agent("Summary", "cloud", desk.tabs("Nothing of it", {"cases/**": "read"}))
    ask = {"model": "AirRoutes", "type": "airport"}

    model = desk.tries("Reader", "cloud", "read_model", model="AirRoutes")  # the cap covers no model yet
    whole = desk.raise_("Reader", "cloud")
    opened = desk.tabs("Cloud safe", models=[AIR | {"default_level": "hidden"}], fields=given[:3])
    gains = desk.gains(opened)
    covering = fields(code="hidden", city="metadata_only", elev="masked")
    tabs = desk.tabs("Cloud safe", models=[AIR | {"default_level": "metadata_only"}], fields=covering)
    assert desk.save(tabs).is_success
    asked = desk.tries("Reader", "cloud", "find_records", where={"code": "LHR"}, **ask)
    unasked = desk.tries("Reader", "cloud", "find_records", where={"desc": "x"}, **ask)  # its own job hides it
    one = desk.raise_("Reader", "cloud")["fields"]
    raised = tabs | {"fields": fields(code="readable", city="metadata_only", elev="masked")}
    just_one = desk.gains(raised)

    assert (model, asked, unasked) == ("not_found", "access.field", "access.field")
    levels = {"AirRoutes.airport.code": "readable", "AirRoutes.airport.city": "masked"}
    assert whole["fields"] == levels | {"AirRoutes.airport.elev": "readable"}  # never the one its job hides
    assert {f["target"]: f["level"] for f in gains["Reader", "cloud"]["fields"]} == whole["fields"]
    assert [f["level"] for f in gains["Namer", "cloud"]["fields"]] == ["metadata_only"] * 3
    assert why(gains["Summary", "cloud"]) == [("AirRoutes", "job", "Nothing of it", "hidden")]
    # The model's other fields were refused too, before the cap covered it: each up to its job, as the cap now stands.
    assert one["AirRoutes.airport.code"] == "readable" and one["AirRoutes.airport.city"] == "masked"
    assert "AirRoutes.airport.desc" not in one
    assert why(just_one["Namer", "cloud"]) == []  # Hidden to Metadata only is a gain
    assert just_one["Namer", "cloud"]["fields"] == [
        {"graph": "airways", "target": "AirRoutes.airport.code", "level": "metadata_only"}
    ]


def test_a_field_the_cap_holds_lower_without_refusing_a_run_is_not_raised_and_the_starter_never_is(
    desk: Desk, client: TestClient, settings: Settings
) -> None:
    _airroutes(client, settings, desk.owner, "grace")
    both = desk.tabs("Reading", models=[AIR | {"default_level": "readable"}])
    desk.agent("Reader", "cloud", both)
    desk.agent("Namer", "cloud", desk.tabs("Names", models=[AIR | {"default_level": "metadata_only"}]))
    capped = desk.tabs("Cloud safe", models=[AIR | {"default_level": "masked"}], fields=fields(code="hidden"))
    assert desk.save(capped).is_success
    where = [{"property": "code", "op": "eq", "value": "LHR"}]
    source = {"kind": "plan", "plan": {"start": {"type": "AirRoutes.airport", "where": where}}}
    panel = {"id": "one", "kind": "table", "title": "One", "source": source}

    untouched = desk.raise_("Reader", "cloud")
    board = desk.tries("Reader", "cloud", "create_board", title="B", spec={"rows": [{"panels": [panel]}]})
    held = desk.gains(capped | {"fields": fields(code="metadata_only")})
    more = desk.gains(capped | {"fields": fields(code="hidden", city="readable")})
    raised = desk.raise_("Reader", "cloud")
    starter = next(p["id"] for p in desk.get("/api/policies") if p["builtin"])
    desk.post(f"/api/policies/{starter}/attachments", {"connection_id": desk.ids["cloud"]})
    desk.reads("Summariser", "cloud", "cases/2026/014/sheet.md")

    assert board == "access.field"  # a board sends nothing itself, and names the cap that refused it all the same
    assert untouched == {"fields": {}, "paths": [], "closed": []}  # city is Masked there, and refused no run
    assert raised["fields"] == {"AirRoutes.airport.code": "readable"}
    assert held["Namer", "cloud"]["fields"][0]["level"] == "metadata_only"
    assert why(more["Namer", "cloud"]) == [("AirRoutes.airport.city", "job", "Names", "metadata_only")]
    assert desk.raise_("Summariser", "cloud") == {"fields": {}, "paths": [], "closed": []}


def care(desk: Desk) -> None:
    """A published model ``Care``: ``Patient`` extends ``Person`` and inherits its ``name`` and ``phone``."""
    models = "/api/graphs/airways/models"
    desk.post(models, {"name": "Care"})
    person = {"name": "Person", "properties": [{"name": "name", "key": True}, {"name": "phone"}]}
    desk.post(f"{models}/Care/draft/node-types", person)
    desk.post(f"{models}/Care/draft/node-types", {"name": "Patient", "extends": "Person"})
    desk.post(f"{models}/Care/publish", {"note": "test"})


def levels(desk: Desk) -> dict[str, str]:
    """What ``Cloud safe`` alone would give ``Reader`` of each field of ``Care``, by its saved rows."""
    cap = desk.get(f"/api/policies/{desk.ids['Cloud safe']}")
    found = desk.get("/api/policies/check", agent=desk.ids["Reader"], destination=desk.ids["cloud"])
    assert cap["version"] == found["raise"]["version"]
    return {f["target"]: f["cap"] for f in found["fields"] if f["target"].startswith("Care.")}


@pytest.mark.parametrize(
    ("covered", "rows", "kept_by_job", "refused", "names", "blocked"),
    [
        # A parent raised on a model the cap covers: the subtype stays.
        (True, {}, "", "Person", {"Care.Person.name"}, set()),
        # A subtype the cap holds with its parent's row: its name is not raised, and it says so.
        (True, {"Care.Person.name": "hidden"}, "", "Patient", set(), {"Care.Patient.name"}),
        # A wildcard row on a model the cap did not cover: what the job keeps stays shut.
        (False, {"*.phone": "readable"}, "phone", "Person", {"Care.Person.name", "Care.Patient.name"}, set()),
    ],
)
def test_a_raise_saved_opens_the_fields_it_names_and_no_other(
    desk: Desk,
    client: TestClient,
    settings: Settings,
    covered: bool,
    rows: dict[str, str],
    kept_by_job: str,
    refused: str,
    names: set[str],
    blocked: set[str],
) -> None:
    _airroutes(client, settings, desk.owner, "grace")
    care(desk)
    of = {"graph": "airways", "model": "Care"}
    hidden = [{"graph": "airways", "target": f"Care.Person.{kept_by_job}", "level": "hidden"}] if kept_by_job else []
    desk.agent("Reader", "cloud", desk.tabs("Reading", models=[of | {"default_level": "readable"}], fields=hidden))
    capped = desk.tabs(
        "Cloud safe",
        models=[of | {"default_level": "hidden"}] if covered else [],
        fields=[{"graph": "airways", "target": t, "level": v} for t, v in rows.items()],
    )
    assert desk.save(capped).is_success
    desk.tries("Reader", "cloud", "find_records", model="Care", type=refused, where={"name": "Ada"})
    before = levels(desk)

    out = desk.full_raise("Reader", "cloud")
    raised = {f["target"] for f in out["fields"]}
    saved = [{k: f[k] for k in ("graph", "target", "level")} for f in [*out["fields"], *out["kept"]]]
    keep = [f for f in capped["fields"] if f["target"] not in {s["target"] for s in saved}]
    models = [of | {"default_level": "hidden"}]
    assert desk.save(capped | {"models": models, "fields": [*keep, *saved]}).is_success
    after = levels(desk)

    assert {t for t in raised if t.endswith(".name")} == names
    assert {f["target"] for f in out["blocked"]} == blocked
    assert {t for t in after if after[t] != before[t]} == raised  # nothing else moved, and nothing did nothing


def test_a_list_asked_for_an_older_version_of_the_cap_is_refused(desk: Desk) -> None:
    policy = desk.ids["Cloud safe"]
    version = desk.get(f"/api/policies/{policy}")["version"]
    assert desk.save(desk.tabs("Cloud safe", {SHEETS: "none", "cases/sealed/**": "none"})).is_success

    old = client_impact(desk, policy, version)
    now = client_impact(desk, policy, version + 1)

    assert (old.status_code, old.json()["code"]) == (409, "policy.gains_changed")
    assert now.status_code == 200


def client_impact(desk: Desk, policy: str, version: int) -> Any:
    tabs = desk.tabs("Cloud safe", {SHEETS: "read"})
    return desk.client.post(
        f"/api/policies/{policy}/impact", json=tabs, params={"version": version}, headers=desk.owner
    )
