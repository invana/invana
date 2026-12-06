# Air Routes

Airports around the world, the countries and continents that contain them, and the flights between them.
Nothing is stored here: [`prepare.py`](prepare.py) downloads the open dataset and writes the files Invana loads.

## At a glance

| | |
|---|---|
| Shows | A model, a load, and a graph you can walk: airports, routes, the geography around them |
| Needs | The dev stack running and you signed in ([CONTRIBUTING](../../CONTRIBUTING.md)), a Cypher graph database |
| Size | 3,749 nodes and 57,645 edges, 61,394 records; a download of about 1.9 MB |
| Source | [krlawrence/graph](https://github.com/krlawrence/graph/tree/main/sample-data), pinned to one commit |
| Licence | Apache-2.0 |

## What you end up with

```mermaid
flowchart LR
    CN[continent] -->|contains| AP[airport]
    CO[country] -->|contains| AP
    AP -->|route| AP
    V[version]
```

## Contents

| Path | What it is | Format |
|---|---|---|
| [`model/air-routes.linkml.yaml`](model/air-routes.linkml.yaml) | The model `AirRoutes`: 4 node types, 3 edge types | LinkML |
| [`prepare.py`](prepare.py) | Downloads, checks and converts the source into `data/` | Python, standard library only |
| `data/` | Written by `prepare.py`, not committed: one CSV per type | CSV |

| Type | Kind | Key | Records |
|---|---|---|---|
| `airport` | node | `code` (IATA) | 3,504 |
| `country` | node | `code` | 237 |
| `continent` | node | `code` | 7 |
| `version` | node | `code` | 1 |
| `route` | edge, airport to airport | `dist` in miles | 50,637 |
| `continent_contains` | edge, continent to airport | none | 3,504 |
| `country_contains` | edge, country to airport | none | 3,504 |

Both `*_contains` edges are stored as `contains`, as upstream has them. They are two types here because an edge type
has one source type.

## Load

1. Start the stack and sign in, as in [CONTRIBUTING](../../CONTRIBUTING.md#quick-start).
2. Fetch and convert the data:

   ```bash
   python3 demos/air-routes/prepare.py
   ```

3. In Studio, create a Graph on your Cypher connection. Open **Models**, import
   `demos/air-routes/model/air-routes.linkml.yaml` as LinkML, then **Publish** it. A load refuses an unpublished model.
4. Load the records, nodes first:

   ```bash
   uv run --directory engine invana loads create <you>/<graph> ../demos/air-routes/data --model AirRoutes --run --yes
   ```

It takes a few minutes: 61,394 records, one write each. A re-load merges on `code` rather than duplicating.

## Try it

Busiest airports by routes out:

```cypher
MATCH (a:airport)-[r:route]->(:airport)
RETURN a.code, a.city, count(r) AS routes_out ORDER BY routes_out DESC LIMIT 10
```

Two hops between two airports:

```cypher
MATCH p = (:airport {code: 'LHR'})-[:route*1..2]->(:airport {code: 'BLR'})
RETURN p LIMIT 5
```

Airports per country:

```cypher
MATCH (c:country)-[:contains]->(a:airport)
RETURN c.desc, count(a) AS airports ORDER BY airports DESC LIMIT 10
```

## Attribution and licence

| | |
|---|---|
| Data | Air Routes, created by Kelvin R. Lawrence for *Practical Gremlin* |
| Source | <https://github.com/krlawrence/graph>, commit `7caa921` |
| Licence | [Apache-2.0](https://github.com/krlawrence/graph/blob/main/LICENSE) |
| Changed | Split by type, ends translated from internal ids to codes. Nothing else. |

The model and `prepare.py` are Invana's own.
