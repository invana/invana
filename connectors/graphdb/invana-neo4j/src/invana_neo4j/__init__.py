"""The Neo4j connector: portable Cypher, with Neo4j's count store for the schema.

Installed, it registers as the ``neo4j`` connector kind.
"""

from invana.backend.connectors.sources.graph.cypher import CypherConnector, quote


class Neo4jConnector(CypherConnector):
    """Neo4j 5 and later, over Bolt."""

    kind = "neo4j"
    title = "Neo4j"

    async def label_counts(self) -> dict[str, int]:
        """Nodes per label, from the count store rather than a scan."""
        labels = [r["label"] for r in await self.run("CALL db.labels() YIELD label RETURN label")]
        return {
            label: (await self.run(f"MATCH (n:{quote(label)}) RETURN count(n) AS count"))[0]["count"]
            for label in labels
        }

    async def type_counts(self) -> dict[str, int]:
        """Relationships per type, from the count store rather than a scan."""
        types = [
            r["relationshipType"]
            for r in await self.run("CALL db.relationshipTypes() YIELD relationshipType RETURN relationshipType")
        ]
        return {
            name: (await self.run(f"MATCH ()-[r:{quote(name)}]->() RETURN count(r) AS count"))[0]["count"]
            for name in types
        }


__all__ = ["Neo4jConnector"]
