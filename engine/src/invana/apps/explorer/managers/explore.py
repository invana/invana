"""Explorer rules — what an expansion is called, whose session it lands in, and
what a reopened canvas still holds.

An expansion itself is a run: `expand-neighbours@1`, opened by
`invana.runtime.canvas` under the canvas session's lens (GC6 · GC11). This app
owns *what to ask and what it means*; `invana.graph` owns speaking to the
database (migration-plan §2).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.graphs.models import Graph
from invana.apps.graphs.pool import GraphConnectionManager
from invana.apps.graphs.query_service import _resolve_connector
from invana.apps.sessions.models import Session
from invana.apps.sessions.querysets import SessionQuerySet


def expand_prompt(req: Any) -> str:
    """The user row of an expand turn (docs/for-developers/modules/explore/features/boards.md)."""
    qualifier = ""
    if getattr(req, "edge_label", None):
        qualifier = f'"{req.edge_label}" '
    elif getattr(req, "neighbor_label", None):
        qualifier = f'"{req.neighbor_label}" '
    direction = {"in": " (incoming)", "out": " (outgoing)"}.get(req.direction, "")
    return f'Expand {qualifier}neighbours of "{req.vertex_id}"{direction}'


class ExploreManager:
    sessions_qs = SessionQuerySet()

    async def owned_session(
        self, session: AsyncSession, *, graph: Graph, actor_id: str, session_id: str | None
    ) -> Session | None:
        """The session an expansion lands in, when the caller owns it in this Graph.

        Best-effort: an unknown or foreign id is no session rather than an error,
        so a bad id never breaks the expansion itself — it just runs unrecorded
        in a thread.
        """
        if not session_id:
            return None
        sess = await self.sessions_qs.get(session, session_id)
        if sess is None or sess.graph_id != graph.id or sess.created_by_id != actor_id:
            return None
        return sess

    async def resolve_elements(
        self,
        session: AsyncSession,
        *,
        graph: Graph,
        manager: GraphConnectionManager,
        vertex_ids: list[str],
    ) -> tuple[list[str], list[str]]:
        """Split *vertex_ids* into the ones the graph still holds and the ones it does not.

        One query for the whole canvas rather than one per node: a reopened canvas
        asks this once, on hydrate, and marking a hundred elements should not cost a
        hundred round trips.
        """
        if not vertex_ids:
            return [], []
        _, connector = await _resolve_connector(session, graph=graph, manager=manager)
        result = await connector.execute(
            "MATCH (n) WHERE n.id IN $ids RETURN collect(DISTINCT n.id) AS present",
            parameters={"ids": vertex_ids},
        )
        rows = getattr(result, "records", None) or getattr(result, "rows", None) or []
        present = set()
        for row in rows:
            values = row.get("present") if isinstance(row, dict) else None
            if values:
                present.update(str(v) for v in values)
        ordered_present = [vid for vid in vertex_ids if vid in present]
        missing = [vid for vid in vertex_ids if vid not in present]
        return ordered_present, missing

    async def type_counts(
        self,
        session: AsyncSession,
        *,
        graph: Graph,
        manager: GraphConnectionManager,
    ) -> tuple[list[tuple[str, int | None]], list[tuple[str, int | None]], bool]:
        """Every node and edge type in the graph, with counts where the vendor has them.

        Two calls, not one per label: counting 40 labels one at a time is 40 round
        trips for a panel that opens with the page. A vendor that cannot count
        returns ``None`` from the reader, and the labels come back with no numbers
        rather than the panel coming back empty (selection-and-the-panel.md SP8).
        """
        _, connector = await _resolve_connector(session, graph=graph, manager=manager)
        reader = connector.schema_reader

        node_counts = await reader.get_node_label_counts()
        edge_counts = await reader.get_edge_label_counts()
        counted = node_counts is not None or edge_counts is not None

        if node_counts is None or edge_counts is None:
            # Fall back to the label lists so the panel still names every type.
            node_labels = await reader.get_node_labels()
            edge_labels = await reader.get_edge_labels()
            nodes = [(label, None if node_counts is None else node_counts.get(label, 0)) for label in node_labels]
            edges = [(label, None if edge_counts is None else edge_counts.get(label, 0)) for label in edge_labels]
        else:
            nodes = [(label, int(count)) for label, count in node_counts.items()]
            edges = [(label, int(count)) for label, count in edge_counts.items()]

        # Biggest first — the types that dominate the graph read first. Unknown
        # counts keep the vendor's own order.
        nodes.sort(key=lambda row: (row[1] is None, -(row[1] or 0), row[0]))
        edges.sort(key=lambda row: (row[1] is None, -(row[1] or 0), row[0]))
        return nodes, edges, counted
