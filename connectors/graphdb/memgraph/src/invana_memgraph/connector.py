"""The Memgraph connector: portable Cypher over Bolt.

Memgraph has no ``elementId()``: a node's id is its integer ``id()``, which the
driver returns as a string, so a node is found, a node's edges are ordered and a
neighbourhood's members are compared by that instead.

Its indexes and constraints have no names and their own syntax
(``CREATE INDEX ON :airport(code)``), so they are read and matched by what they
index.

Its ``PROFILE`` answers with rows (operator, actual hits) rather than a plan
tree, so ``explain`` reads those.

Its package's manifest names it; the engine imports it on first use.
"""

from invana.backend.connectors.sources.graph.base import (
    CompiledQuery,
    ExplainPlan,
    ExplainStep,
    IndexInfo,
    IndexKind,
    scan_warnings,
)
from invana.backend.connectors.sources.graph.cypher import CypherConnector

INDEX_TYPES = {"label+property": IndexKind.RANGE, "point": IndexKind.POINT}  # SHOW INDEX INFO's types


def _keys(value: str | list[str]) -> tuple[str, ...]:
    return (value,) if isinstance(value, str) else tuple(value)


class MemgraphConnector(CypherConnector):
    """Memgraph, the in-memory graph database, over Bolt."""

    node_id = "id"
    node_by_id = "id(n) = toInteger($id)"
    edge_order = "id(r)"

    async def explain(self, compiled: CompiledQuery) -> ExplainPlan:
        rows = await self.run("PROFILE " + compiled.text, **compiled.params)
        steps = []
        for row in rows:
            operator = str(row["OPERATOR"]).strip(" *|")
            indexed = "Property" in operator.split(" ")[0]  # ScanAllByLabelProperty… reads an index
            hits = str(row["ACTUAL HITS"]).strip()
            if operator:
                steps.append(
                    ExplainStep(
                        operator=operator,
                        actual_rows=int(hits) if hits.isdigit() else None,
                        index=operator if indexed else None,
                    )
                )
        filtered = any(n.where for n in [compiled.match.start, *(h.node for h in compiled.match.hops)])
        return ExplainPlan(steps=steps, warnings=scan_warnings(steps, filtered))

    async def indexes(self) -> list[IndexInfo]:
        found = [
            IndexInfo(label=r["label"], keys=_keys(r["property"]), kind=INDEX_TYPES[r["index type"]])
            for r in await self.run("SHOW INDEX INFO")
            if r["index type"] in INDEX_TYPES
        ]
        found += [
            IndexInfo(label=r["label"], keys=_keys(r["properties"]), kind=IndexKind.UNIQUE)
            for r in await self.run("SHOW CONSTRAINT INFO")
            if r["constraint type"] == "unique"
        ]
        return sorted(found, key=lambda i: (i.label, i.keys, i.kind))
