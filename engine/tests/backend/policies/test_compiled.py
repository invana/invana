"""A compiled policy: each field, path and tool resolves to what the job and the cap allow."""

import asyncio
import ipaddress
import time
import uuid

from invana.backend.ai.tools.boards import _known
from invana.backend.ai.tools.registry import ToolRun
from invana.backend.boards.spec import AggregateSource
from invana.backend.connectors.connections import Connection
from invana.backend.ontology.models.base import Content, Model, NodeTypeShape, Property
from invana.backend.policies.compiled import Policy, Reach, graph_view
from invana.backend.policies.destinations import is_private
from invana.backend.policies.errors import FieldRefused
from invana.backend.policies.models import FileAccess, Level, Mode, PolicyField, PolicyModel, PolicyRecords

GRAPH = uuid.uuid4()
CARE = Model(id=uuid.uuid4(), name="Care", graph_id=GRAPH)
BILLING = Model(id=uuid.uuid4(), name="Billing", graph_id=GRAPH)
STORE = uuid.uuid4()


def _models() -> list[tuple[Model, Content]]:
    patient = NodeTypeShape(
        name="Patient",
        properties=[
            Property(name="id", key=True),
            Property(name="name", tags=["pii"]),
            Property(name="email", tags=["pii"]),
            Property(name="age"),
        ],
    )
    invoice = NodeTypeShape(name="Invoice", properties=[Property(name="total")])
    return [(CARE, Content(node_types=[patient])), (BILLING, Content(node_types=[invoice]))]


def _policy(
    *,
    models: dict[Model, Level] | None = None,
    fields: dict[str, Level] | None = None,
    paths: tuple[tuple[str, FileAccess], ...] = (),
    tools: dict[uuid.UUID | None, dict[str, Mode]] | None = None,
    records: dict[str, list[dict]] | None = None,
    builtin: bool = False,
) -> Policy:
    pid = uuid.uuid4()
    return Policy(
        id=pid,
        name="p",
        version=1,
        builtin=builtin,
        models=tuple(
            PolicyModel(policy_id=pid, graph_id=GRAPH, model_id=m.id, default_level=lv)
            for m, lv in (models or {}).items()
        ),
        fields=tuple(
            PolicyField(policy_id=pid, graph_id=GRAPH, target=t, level=lv) for t, lv in (fields or {}).items()
        ),
        records=tuple(
            PolicyRecords(policy_id=pid, graph_id=GRAPH, type=t, filter=f) for t, f in (records or {}).items()
        ),
        paths={STORE: paths},
        tools=tools or {},
    )


def _reach(job: Policy | None, cap: Policy | None) -> Reach:
    models = _models()
    return Reach(
        job=job,
        cap=cap,
        job_view=graph_view(job, GRAPH, models) if job else None,
        cap_view=graph_view(cap, GRAPH, models) if cap else None,
    )


def test_the_stricter_of_job_and_cap_wins_and_names_its_side() -> None:
    job = _policy(models={CARE: Level.READABLE}, fields={"tag:pii": Level.MASKED, "Care.Patient.email": Level.READABLE})
    cap = _policy(
        models={CARE: Level.READABLE},
        fields={"Care.Patient.age": Level.METADATA_ONLY, "Care.Patient.email": Level.SEALED},
    )
    reach = _reach(job, cap)

    assert reach.field("Care.Patient", "id").level is Level.READABLE
    assert reach.field("Care.Patient", "id").limited_by is None
    name = reach.field("Care.Patient", "name")  # the tag row
    assert (name.level, name.limited_by) == (Level.MASKED, "job")
    age = reach.field("Care.Patient", "age")
    assert (age.level, age.limited_by) == (Level.METADATA_ONLY, "cap")
    email = reach.field("Care.Patient", "email")  # the exact row beats the tag, but the cap seals it
    assert (email.job, email.level, email.limited_by) == (Level.READABLE, Level.SEALED, "cap")
    assert email.level.unnamed and Level.HIDDEN.unnamed and not Level.METADATA_ONLY.unnamed


def test_a_read_through_which_records_on_a_sealed_field_is_refused_and_one_on_a_hidden_field_is_not() -> None:
    which = {"Care.Patient": [{"property": "age", "op": "gte", "value": "18"}]}
    job = _policy(models={CARE: Level.READABLE}, records=which)

    def within(cap_level: Level) -> object:
        cap = _policy(models={CARE: Level.READABLE}, fields={"Care.Patient.age": cap_level})
        run = ToolRun(database=None, pool=None, principal=None, settings=None, record=None, reach=_reach(job, cap))  # type: ignore[arg-type]
        return asyncio.run(run.within("find_records", "Care", "Patient"))

    assert [f.property for f in within(Level.HIDDEN)] == ["age"]  # type: ignore[attr-defined]
    try:
        within(Level.SEALED)
    except FieldRefused as refused:
        assert (refused.code, refused.extra["side"], refused.extra["target"]) == (
            "access.field",
            "cap",
            "Care.Patient.age",
        )
    else:
        raise AssertionError("a Which records on a Sealed field was not refused")


def test_a_board_an_agent_lays_out_may_not_group_by_a_sealed_field() -> None:
    job = _policy(models={CARE: Level.READABLE}, fields={"Care.Patient.age": Level.SEALED})
    run = ToolRun(database=None, pool=None, principal=None, settings=None, record=None, reach=_reach(job, job))  # type: ignore[arg-type]

    def lay_out(prop: str) -> None:
        plan = {"start": {"type": "Care.Patient"}}
        source = AggregateSource(
            kind="aggregate", plan=plan, group_by={"property": prop}, measures=[{"name": "n", "fn": "count"}]
        )  # type: ignore[arg-type]
        asyncio.run(_known(run, "create_board", [source]))

    lay_out("name")  # Readable: it may
    try:
        lay_out("age")
    except FieldRefused as refused:
        assert (refused.code, refused.extra["target"]) == ("access.field", "Care.Patient.age")
    else:
        raise AssertionError("a board grouped by a Sealed field was not refused")


def test_a_model_not_covered_no_job_or_no_cap_sees_nothing() -> None:
    job = _policy(models={CARE: Level.READABLE})
    assert _reach(job, job).field("Billing.Invoice", "total").level is Level.HIDDEN
    assert _reach(None, job).field("Care.Patient", "id").limited_by == "job"
    assert _reach(job, None).field("Care.Patient", "id").limited_by == "cap"


def test_the_starter_covers_every_model_at_metadata_only() -> None:
    starter = _policy(builtin=True)
    reach = _reach(starter, starter)
    assert reach.field("Billing.Invoice", "total").level is Level.METADATA_ONLY
    assert reach.field("Care.Patient", "name").level is Level.METADATA_ONLY


def test_paths_none_wins_the_most_specific_wins_and_a_cap_never_limits_a_write() -> None:
    job = _policy(paths=(("notes/*", FileAccess.READ_WRITE), ("notes/private/*", FileAccess.NONE)))
    cap = _policy(paths=(("notes/*", FileAccess.NONE),))
    reach = _reach(job, cap)

    assert reach.path(STORE, "notes/private/a.md").access is FileAccess.NONE
    assert reach.path(STORE, "notes/a.md").limited_by == "cap"  # reading is capped
    assert reach.path(STORE, "notes/a.md", write=True).limited_by is None  # writing is the job's alone
    assert reach.path(STORE, "other.md", write=True).limited_by == "job"


def test_a_tools_mode_is_settings_then_the_job_and_an_mcp_tool_needs_a_cap() -> None:
    job = _policy(tools={STORE: {"post_message": Mode.ALLOW}, None: {"read_file": Mode.ASK}})
    assert _reach(job, job).tool(STORE, "post_message", in_settings=True).mode is Mode.ALLOW
    assert _reach(job, job).tool(STORE, "post_message", in_settings=False).limited_by == "settings"
    assert _reach(job, job).tool(STORE, "delete_channel", in_settings=True).limited_by == "job"  # not named: deny
    assert _reach(job, None).tool(STORE, "post_message", in_settings=True).limited_by == "cap"
    assert _reach(job, None).tool(None, "read_file").mode is Mode.ASK
    assert _reach(job, None).tool(None, "read_model").mode is Mode.ALLOW  # Invana's own, not named: allow


def test_the_check_resolves_200_fields_in_under_5_ms() -> None:
    reach = _reach(_policy(models={CARE: Level.READABLE}, fields={"tag:pii": Level.MASKED}), _policy(builtin=True))
    began = time.perf_counter()
    for i in range(200):
        reach.field("Care.Patient", ("id", "name", "email", "age")[i % 4])
    assert (time.perf_counter() - began) * 1000 < 5


def test_a_destination_on_loopback_or_a_listed_network_is_private_and_one_without_a_host_is_cloud() -> None:
    local = Connection(name="ollama", kind="ollama", config={"url": "http://127.0.0.1:11434"})
    office = Connection(name="lab", kind="openai-compatible", config={"url": "http://8.8.8.8/v1"})
    sdk = Connection(name="sdk", kind="claude-agent-sdk", config={})

    assert asyncio.run(is_private(local, []))
    assert not asyncio.run(is_private(office, []))
    assert asyncio.run(is_private(office, [ipaddress.ip_network("8.8.8.0/24")]))
    assert not asyncio.run(is_private(sdk, []))
