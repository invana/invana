"""Business logic for graph-scoped endpoints — Graph CRUD + membership.

Functions flush but do not commit — the route handler commits at end-of-request.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.graphs.models import (
    Graph,
    GraphConnection,
    GraphMember,
    GraphStatus,
)
from invana.apps.graphs.schemas import (
    SECTION_BLOCKED_BY,
    SECTION_GATE,
    SETUP_GATES,
    SETUP_REQUIRED,
    SETUP_SECTIONS,
    SETUP_SKIPPABLE,
    GraphCreate,
    GraphRead,
    GraphUpdate,
)
from invana.core.auth.models import User
from invana.core.events import actions
from invana.core.events.services import current_trace_id, diff_changed_fields, emit_event

# ---------------------------------------------------------------------------
# Graph container CRUD (docs/for-developers/modules/identity-and-access/spec.md)
# ---------------------------------------------------------------------------


async def create_graph(session: AsyncSession, *, owner: User, payload: GraphCreate) -> GraphRead:
    """Create a Graph and attach the creator as its member (binary access,
    docs/for-developers/modules/identity-and-access/features/membership.md)."""
    slug = payload.slug.lower()
    existing = await session.execute(select(Graph).where(Graph.created_by_id == owner.id, Graph.slug == slug))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"You already have a graph with slug '{slug}'.",
        )

    graph = Graph(
        slug=slug,
        name=payload.name,
        instructions=payload.instructions,
        created_by_id=owner.id,
        setup_state={},
    )
    session.add(graph)
    await session.flush()

    session.add(GraphMember(graph_id=graph.id, user_id=owner.id))
    await session.flush()

    # Every graph is born with its agents — Explorer (the default), Query and
    # Modeller (docs/for-developers/modules/agents/spec.md). A session that names none still has one, so the
    # header can always say which mind is answering.
    from invana.apps.agents.services import seed_agents  # noqa: PLC0415

    await seed_agents(session, graph=graph)
    await session.flush()

    await emit_event(
        session,
        action=actions.GRAPH_CREATE,
        target_kind=actions.TARGET_GRAPH,
        target_id=graph.id,
        graph_id=graph.id,
        actor_id=owner.id,
        details={"slug": graph.slug, "name": graph.name},
        trace_id=current_trace_id(),
    )
    # Implicit member.add of the owner — surfaces as a parallel event so the
    # graph's audit trail shows who joined and when.
    await emit_event(
        session,
        action=actions.MEMBER_ADD,
        target_kind=actions.TARGET_MEMBER,
        target_id=owner.id,
        graph_id=graph.id,
        actor_id=owner.id,
        details={"via": "graph.create"},
        trace_id=current_trace_id(),
    )

    return await _serialize_graph(session, graph)


async def list_graphs_for_user(
    session: AsyncSession,
    *,
    user_id: str,
    include_archived: bool = False,
) -> list[GraphRead]:
    """Return Graphs the user is a member of, most recently updated first.

    Archived graphs are hidden by default — they drop out of the main list into
    the Studio's "Archived" filter (which passes ``include_archived=True``).
    Archiving never blocks access: an archived graph is still reachable by URL
    and still queryable.
    """
    stmt = (
        select(Graph)
        .join(GraphMember, GraphMember.graph_id == Graph.id)
        .where(GraphMember.user_id == user_id)
        .order_by(Graph.updated_at.desc())
    )
    if not include_archived:
        stmt = stmt.where(Graph.status == GraphStatus.active)
    rows = (await session.execute(stmt)).scalars().unique().all()
    return [await _serialize_graph(session, g) for g in rows]


async def get_graph_detail(session: AsyncSession, *, graph: Graph) -> GraphRead:
    return await _serialize_graph(session, graph)


async def update_graph(
    session: AsyncSession,
    *,
    graph: Graph,
    payload: GraphUpdate,
    actor_id: str,
) -> GraphRead:
    data = payload.model_dump(exclude_unset=True)
    before = {f: getattr(graph, f) for f in data}
    for field, value in data.items():
        setattr(graph, field, value)
    instructions_completed = False
    if "instructions" in data and graph.instructions and graph.instructions.strip():
        already_complete = bool((graph.setup_state or {}).get("instructions", {}).get("completed_at"))
        _mark_section(graph, "instructions", "complete")
        instructions_completed = not already_complete
    await session.flush()
    after = {f: getattr(graph, f) for f in data}
    changed = diff_changed_fields(before, after, fields=list(data))
    if changed:
        await emit_event(
            session,
            action=actions.GRAPH_UPDATE,
            target_kind=actions.TARGET_GRAPH,
            target_id=graph.id,
            graph_id=graph.id,
            actor_id=actor_id,
            details={"changed": changed, "name": graph.name},
            trace_id=current_trace_id(),
        )
    if instructions_completed:
        await emit_event(
            session,
            action=actions.SETUP_COMPLETE,
            target_kind=actions.TARGET_GRAPH,
            target_id=graph.id,
            graph_id=graph.id,
            actor_id=actor_id,
            details={"section": "instructions", "via": "graph.update"},
            trace_id=current_trace_id(),
        )
    return await _serialize_graph(session, graph)


async def delete_graph(
    session: AsyncSession,
    *,
    graph: Graph,
    actor_id: str,
) -> None:
    # Emit the event BEFORE deleting so the FK to graphs.id still resolves at
    # insert. The cascade (events.graph_id ON DELETE SET NULL) flips graph_id
    # to NULL on commit — fine, the per-graph view is unreachable for a
    # deleted graph anyway. `details.slug` + `details.name` carry the human
    # context the row lost when the FK went null.
    await emit_event(
        session,
        action=actions.GRAPH_DELETE,
        target_kind=actions.TARGET_GRAPH,
        target_id=graph.id,
        graph_id=graph.id,
        actor_id=actor_id,
        details={"slug": graph.slug, "name": graph.name},
        trace_id=current_trace_id(),
    )
    await session.delete(graph)
    await session.flush()


# ---------------------------------------------------------------------------
# GraphConnection sub-resource — /u/{username}/{graphSlug}/connection
# ---------------------------------------------------------------------------


async def get_graph_connection(session: AsyncSession, *, graph_id: str) -> GraphConnection | None:
    stmt = select(GraphConnection).where(GraphConnection.graph_id == graph_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def put_graph_connection(
    session: AsyncSession,
    *,
    graph: Graph,
    payload,  # GraphConnectionCreate
    encryption_key: str,
    actor_id: str,
) -> tuple[GraphConnection, bool]:
    """Create or replace the Graph's connection. Returns (connection, created)."""
    from invana.apps.graphs.encryption import encrypt_credentials  # noqa: PLC0415
    from invana.apps.graphs.store import GraphConnectionStore  # noqa: PLC0415

    existing = await get_graph_connection(session, graph_id=graph.id)
    store = GraphConnectionStore()
    if existing is None:
        connection = await store.create(session, data=payload, encryption_key=encryption_key)
        connection.graph_id = graph.id
        # Saving connection details completes the graph_info wizard section
        # (re-applies on every save so a prior reset is undone).
        _mark_section(graph, "graph_info", "complete")
        await session.flush()
        await emit_event(
            session,
            action=actions.CONNECTION_ATTACH,
            target_kind=actions.TARGET_CONNECTION,
            target_id=connection.id,
            graph_id=graph.id,
            actor_id=actor_id,
            details={
                "uri": connection.uri,
                "connector_class": connection.connector_class,
                "database": connection.database,
                "read_only": connection.read_only,
            },
            trace_id=current_trace_id(),
        )
        return connection, True

    # Replace: update all fields. connector_class is immutable once set.
    if payload.connector_class != existing.connector_class:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="connector_class cannot be changed once a connection is established.",
        )
    before = {
        "uri": existing.uri,
        "database": existing.database,
        "read_only": existing.read_only,
        "has_auth": existing.auth_encrypted is not None,
    }
    existing.uri = payload.uri
    # Blank means "the connector's default" (CD8) — unlike credentials, an empty
    # database field clears the stored name rather than keeping it.
    existing.database = (payload.database or "").strip() or None
    existing.read_only = payload.read_only
    if payload.auth:
        existing.auth_encrypted = encrypt_credentials(payload.auth, encryption_key)
    # Manually-declared version (docs/for-developers/modules/graph-connectors/features/capabilities.md) — fallback for
    # backends we can't auto-detect.
    # A successful auto-detect on the reconnect below overrides it.
    declared = (payload.server_version or "").strip() or None
    if declared:
        from invana.apps.graphs.compatibility import compatibility_status_for  # noqa: PLC0415

        existing.server_version = declared
        existing.server_version_source = "declared"
        existing.compatibility_status = compatibility_status_for(existing.connector_class, declared)
        existing.version_acknowledged = False
    existing.status = "CONNECTING"
    _mark_section(graph, "graph_info", "complete")
    await session.flush()
    after = {
        "uri": existing.uri,
        "database": existing.database,
        "read_only": existing.read_only,
        "has_auth": existing.auth_encrypted is not None,
    }
    changed = diff_changed_fields(
        before,
        after,
        fields=["uri", "database", "read_only", "has_auth"],
    )
    if changed:
        await emit_event(
            session,
            action=actions.CONNECTION_UPDATE,
            target_kind=actions.TARGET_CONNECTION,
            target_id=existing.id,
            graph_id=graph.id,
            actor_id=actor_id,
            details={"changed": changed, "uri": existing.uri},
            trace_id=current_trace_id(),
        )
    return existing, False


async def test_connection_credentials(
    *,
    uri: str,
    connector_class: str,
    auth: dict,
    database: str | None = None,
    timeout_s: float = 10.0,
) -> dict:
    """Build a transient connector and try to connect. Returns {ok, latency_ms?, error?}.

    The connector is never registered with the manager — it's discarded after
    the test. Used by the studio's "Test Connection" button to validate
    credentials before saving them.
    """
    import asyncio  # noqa: PLC0415
    import contextlib  # noqa: PLC0415
    import time  # noqa: PLC0415

    from invana.core.utils import import_class_from_dotted_path  # noqa: PLC0415

    try:
        ConnectorClass = import_class_from_dotted_path(connector_class)
    except Exception as exc:
        return {"ok": False, "error": f"Unknown connector '{connector_class}': {exc}"}

    # Only pass the database through when one is named — a blank field means the
    # connector's own default, and connectors that don't address databases at all
    # (Gremlin) would otherwise be handed a keyword they ignore.
    kwargs = dict(auth)
    if (database or "").strip():
        kwargs["database"] = database.strip()
    try:
        connector = ConnectorClass(uri=uri, **kwargs)
    except Exception as exc:
        return {"ok": False, "error": f"Could not build connector: {exc}"}

    t0 = time.monotonic()
    try:
        await asyncio.wait_for(connector.connect(), timeout=timeout_s)
        latency_ms = int((time.monotonic() - t0) * 1000)
        # connect() already auto-detected the server version
        # (docs/for-developers/modules/graph-connectors/features/capabilities.md). Capture it
        # here so the version is sourced from the database itself, not user input.
        resolved = connector.resolve_capabilities()
    except TimeoutError:
        return {"ok": False, "error": f"Connect timed out after {timeout_s:.0f}s."}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        with contextlib.suppress(Exception):
            await connector.disconnect()

    return {
        "ok": True,
        "latency_ms": latency_ms,
        "server_version": str(resolved.version) if resolved.version else None,
        "compatibility_status": resolved.status.value,
    }


async def delete_graph_connection(
    session: AsyncSession,
    *,
    graph: Graph,
    actor_id: str,
) -> GraphConnection | None:
    """Hard-delete the Graph's connection. Returns the removed row for manager cleanup."""
    connection = await get_graph_connection(session, graph_id=graph.id)
    if connection is None:
        return None
    snapshot = {
        "uri": connection.uri,
        "connector_class": connection.connector_class,
        "database": connection.database,
    }
    conn_id = connection.id
    await session.delete(connection)
    # Removing the connection un-completes the graph_info wizard section.
    _mark_section(graph, "graph_info", "reset")
    await emit_event(
        session,
        action=actions.CONNECTION_DELETE,
        target_kind=actions.TARGET_CONNECTION,
        target_id=conn_id,
        graph_id=graph.id,
        actor_id=actor_id,
        details=snapshot,
        trace_id=current_trace_id(),
    )
    return connection


# ---------------------------------------------------------------------------
# Setup (docs/for-developers/modules/platform/features/setup.md)
# ---------------------------------------------------------------------------


def _mark_section(graph: Graph, section: str, action: str) -> None:
    """Mutate graph.setup_state to record a section action.

    ``action`` is ``complete`` | ``skip`` | ``reset``. A required section cannot be
    skipped (``SETUP_REQUIRED``) — the caller must validate first.

    Only a **skip** is stored (CM9). ``complete`` is kept because the instructions
    edit path still stamps a time worth showing on the timeline; whether a section
    is done is decided by :func:`derive_setup_state`, never by this column.
    """
    state = dict(graph.setup_state or {})
    now = datetime.now(UTC).isoformat()
    if action == "complete":
        state[section] = {"completed_at": now}
    elif action == "skip":
        state[section] = {"skipped_at": now}
    elif action == "reset":
        state.pop(section, None)
    graph.setup_state = state


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


async def derive_setup_state(session: AsyncSession, graph: Graph) -> dict[str, dict]:
    """Read setup progress off the Graph itself
    (docs/for-developers/modules/platform/features/setup.md · CM8).

    A section is done when the thing it asks for **exists** — nothing has to tell
    setup that an import ran, a model published or a skill was written, so a step
    finished from the CLI or by another member is done without a second path
    (SU1). Each section reports::

        {"done": bool, "completed_at": str | None, "skipped_at": str | None,
         "required": bool, "gate": str | None, "blocked_by": str | None,
         "broken": str | None}

    ``completed_at`` is the moment the fact came into being (the connection row,
    the first published version, the first succeeded run) where a timestamp
    exists, so Studio can draw the steps as a timeline. ``broken`` is a step that
    was done and stopped being true — an unreachable database, a rejected key —
    and it carries what was stored about the failure, never an invented reason.

    The stored column contributes exactly one thing: ``skipped_at`` on an optional
    section, plus the instructions stamp, which is the only completion time the
    schema records.
    """
    from invana.apps.datasets.models import Dataset, ImportJob  # noqa: PLC0415
    from invana.apps.llm_providers.models import LLMProvider  # noqa: PLC0415
    from invana.apps.modeller.models import GraphModel, GraphVersion, NodeTypeDefinition  # noqa: PLC0415
    from invana.apps.skills.models import Skill  # noqa: PLC0415

    stored = graph.setup_state or {}

    # A connection cannot be saved without a passing test (connect-a-database.md
    # CD2), so the row existing *is* the test. A later health check that errored
    # does not un-attach it — it breaks it.
    connection = (
        (
            await session.execute(
                select(GraphConnection).where(GraphConnection.graph_id == graph.id),
            )
        )
        .scalars()
        .first()
    )

    # A published version on a model this Graph authored. The introspected mirror
    # is not authorship (CM6) — it is regenerated from the database and nobody
    # decided any of it.
    authored_versions, first_publish_at = (
        await session.execute(
            select(
                func.count(GraphVersion.id),
                func.min(func.coalesce(GraphVersion.activated_at, GraphVersion.created_at)),
            )
            .join(GraphModel, GraphModel.id == GraphVersion.model_id)
            .where(
                GraphModel.graph_id == graph.id,
                GraphModel.origin != "introspected",
                GraphVersion.status == "active",
            ),
        )
    ).one()

    # A dataset row means files were registered; a **succeeded** run means records
    # landed in the graph. Only the second one is "data is in"
    # (docs/for-developers/modules/bring-data-in/features/inspect-what-landed.md).
    first_import_at = (
        await session.execute(
            select(func.min(ImportJob.finished_at))
            .join(Dataset, Dataset.id == ImportJob.dataset_id)
            .where(Dataset.graph_id == graph.id, ImportJob.status == "succeeded"),
        )
    ).scalar_one_or_none()

    # Records already in the database count (SU11). Introspection writes the
    # mirror; a node type in it means the database holds that label, so a Graph
    # pointed at a populated database is grounded on arrival and is never asked to
    # import its own data to satisfy a checklist.
    introspected_labels, introspected_at = (
        await session.execute(
            select(
                func.count(NodeTypeDefinition.id),
                func.min(func.coalesce(GraphVersion.activated_at, GraphVersion.created_at)),
            )
            .join(GraphVersion, GraphVersion.id == NodeTypeDefinition.version_id)
            .join(GraphModel, GraphModel.id == GraphVersion.model_id)
            .where(
                GraphModel.graph_id == graph.id,
                GraphModel.origin == "introspected",
                GraphVersion.status == "active",
            ),
        )
    ).one()

    # The Graph's default provider is what an agent without one of its own uses
    # (providers-and-models.md C5), so it is the one that has to work. Save stores
    # it; the ping proves it (C3), and until it has been proved the step is not
    # done — the whole point is that the first question does not fail on
    # configuration.
    default_provider = (
        (
            await session.execute(
                select(LLMProvider).where(LLMProvider.graph_id == graph.id, LLMProvider.is_default.is_(True)),
            )
        )
        .scalars()
        .first()
    )

    first_skill_at = (
        await session.execute(
            select(func.min(Skill.created_at)).where(Skill.graph_id == graph.id),
        )
    ).scalar_one_or_none()

    instructions_written = bool((graph.instructions or "").strip())
    data_landed_at = first_import_at or (introspected_at if introspected_labels else None)

    facts: dict[str, tuple[bool, str | None, str | None]] = {
        "graph_info": (
            connection is not None,
            _iso(connection.created_at) if connection is not None else None,
            "The database was unreachable at the last health check."
            if connection is not None and connection.status == "ERROR"
            else None,
        ),
        "model": (authored_versions > 0, _iso(first_publish_at), None),
        "datasets": (data_landed_at is not None, _iso(data_landed_at), None),
        "providers": (
            default_provider is not None and default_provider.last_ping_ok is True,
            _iso(default_provider.last_ping_at) if default_provider is not None else None,
            default_provider.last_ping_error
            if default_provider is not None and default_provider.last_ping_ok is False
            else None,
        ),
        # The schema keeps no "instructions written at"; the stored stamp is it.
        "instructions": (instructions_written, stored.get("instructions", {}).get("completed_at"), None),
        "skills": (first_skill_at is not None, _iso(first_skill_at), None),
    }

    state: dict[str, dict] = {}
    for section in SETUP_SECTIONS:
        done, completed_at, broken = facts[section]
        skipped_at = stored.get(section, {}).get("skipped_at") if section in SETUP_SKIPPABLE else None
        blocks = SECTION_BLOCKED_BY.get(section)
        state[section] = {
            "done": done,
            "completed_at": completed_at if done else None,
            "skipped_at": skipped_at,
            "required": section in SETUP_REQUIRED,
            "gate": SECTION_GATE.get(section),
            # A blocked step names what unblocks it rather than offering a form
            # that would refuse it (SU12).
            "blocked_by": blocks if (blocks is not None and not done and not facts[blocks][0]) else None,
            "broken": broken if done else None,
        }
    return state


async def update_setup_section(
    session: AsyncSession,
    *,
    graph: Graph,
    section: str,
    action: str,
    actor_id: str,
) -> GraphRead:
    if section not in SETUP_SECTIONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown setup section '{section}'. Expected one of: {', '.join(SETUP_SECTIONS)}.",
        )
    if action == "skip" and section not in SETUP_SKIPPABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Section '{section}' is required and cannot be skipped.",
        )
    _mark_section(graph, section, action)
    await session.flush()
    event_action = {
        "complete": actions.SETUP_COMPLETE,
        "skip": actions.SETUP_SKIP,
        "reset": actions.SETUP_RESET,
    }.get(action)
    if event_action is not None:
        await emit_event(
            session,
            action=event_action,
            target_kind=actions.TARGET_GRAPH,
            target_id=graph.id,
            graph_id=graph.id,
            actor_id=actor_id,
            details={"section": section},
            trace_id=current_trace_id(),
        )
    return await _serialize_graph(session, graph)


async def is_setup_complete(session: AsyncSession, graph: Graph) -> tuple[bool, list[str]]:
    """Return (all_required_done, missing_sections), read off the facts (CM8).

    "Ready" — the Graph can be asked a question. Use :func:`is_gate_open` to ask
    the narrower question a single surface actually has: authoring a model waits
    on the connection, not on an LLM provider (SU3).
    """
    state = await derive_setup_state(session, graph)
    missing = [s for s in SETUP_REQUIRED if not state.get(s, {}).get("done")]
    return (not missing, missing)


async def is_gate_open(session: AsyncSession, graph: Graph, gate: str) -> tuple[bool, list[str]]:
    """Return (gate_open, missing_sections) for one gate — ``connected`` ·
    ``grounded`` · ``answering`` (setup.md §2)."""
    if gate not in SETUP_GATES:
        raise ValueError(f"Unknown setup gate '{gate}'. Expected one of: {', '.join(SETUP_GATES)}.")
    state = await derive_setup_state(session, graph)
    missing = [s for s in SETUP_GATES[gate] if not state.get(s, {}).get("done")]
    return (not missing, missing)


async def _serialize_graph(session: AsyncSession, graph: Graph) -> GraphRead:
    """Hydrate a Graph row into the GraphRead payload (owner_username, member_count, has_connection)."""
    owner = await session.get(User, graph.created_by_id)
    member_count = (
        await session.execute(
            select(func.count()).where(GraphMember.graph_id == graph.id),
        )
    ).scalar_one()
    has_connection = (
        await session.execute(
            select(func.count()).where(GraphConnection.graph_id == graph.id),
        )
    ).scalar_one() > 0

    return GraphRead(
        id=graph.id,
        slug=graph.slug,
        name=graph.name,
        description=graph.description,
        instructions=graph.instructions,
        setup_state=await derive_setup_state(session, graph),
        status=graph.status,
        owner_id=graph.created_by_id,
        owner_username=owner.username if owner else "",
        member_count=member_count,
        has_connection=has_connection,
        max_concurrent_thinkings=graph.max_concurrent_thinkings,
        concurrency_policy=graph.concurrency_policy,
        created_at=graph.created_at,
        updated_at=graph.updated_at,
    )
