---
"invana": patch
---

The test databases have a compose file of their own, and the default install starts a Gremlin database.

- **`docker compose up` starts ArcadeDB** beside Neo4j, Postgres and storage: one Cypher and one Gremlin database.
  Memgraph and JanusGraph stay opt-in (`--profile memgraph`, `--profile janusgraph`, or `--profile extra-dbs`).
- **The throwaway databases the tests use moved to `docker-compose.e2e.yml`**, a project of its own
  (`invana-e2e`): `docker compose -f docker-compose.e2e.yml up -d --wait`. The `test` and `demo` profiles are gone.
