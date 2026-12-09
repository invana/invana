# US air traffic (BTS T-100)

Who flew how much between which airports in 2025: carriers, airports, and one service per carrier and airport pair with
its departures, seats, passengers and freight. Nothing is stored here: [`prepare.py`](prepare.py) reads the Bureau's
table and writes the files Invana loads.

## At a glance

| | |
|---|---|
| Shows | A third model beside [air-routes](../air-routes/), joined to it on the airport code; figures a policy can seal from an agent |
| Needs | The dev stack running and you signed in ([CONTRIBUTING](../../CONTRIBUTING.md)), a Cypher graph database |
| Size | 86,732 records: 21,403 services, 178 carriers, 942 airports, and 64,209 edges; a download of about 9 MB |
| Source | [BTS TranStats](https://www.transtats.bts.gov/), table *T-100 Segment (All Carriers)*, calendar 2025 |
| Licence | US Government work, public domain |

The data is public. The Seal step in the [walkthrough](../README.md#put-them-together) shows how you would hold these
figures back from an agent if they were not.

## What you end up with

```mermaid
flowchart LR
    CA[carrier] -->|operates| SV[service]
    SV -->|departs_from| AP[airport]
    SV -->|arrives_at| AP
```

## Contents

| Path | What it is | Format |
|---|---|---|
| [`model/bts-t100.linkml.yaml`](model/bts-t100.linkml.yaml) | The model `UsAirTraffic`: 3 node types, 3 edge types | LinkML |
| [`prepare.py`](prepare.py) | Downloads the table, sums it by service and writes `data/` | Python, standard library only |
| `data/` | Written by `prepare.py`, not committed: one CSV per type | CSV |

| Type | Kind | Key | Records |
|---|---|---|---|
| `carrier` | node | `code` (BTS carrier code) | 178 |
| `airport` | node, label `bts_airport` | `code` (IATA) | 942 |
| `service` | node | `id`: year, carrier, origin, destination | 21,403 |
| `operates` | edge, carrier to service | none | 21,403 |
| `departs_from` | edge, service to airport | none | 21,403 |
| `arrives_at` | edge, service to airport | none | 21,403 |

- A **service** is one carrier on one ordered airport pair for the whole year. The Bureau reports one row per carrier,
  airport pair, aircraft type and month, so `departures`, `seats`, `passengers` and `freight` are summed. An edge cannot
  carry a third end, which is why the carrier operates a service instead of flying an edge.
- Only scheduled passenger service is kept (`CLASS` = `F`), and a service with fewer than 12 departures in the year is
  left out, which is what keeps this at about 87,000 records. The table has 571,262 rows for 2025.
- `seats`, `passengers` and `freight` carry the tag `commercial`; `departures` and `distance` carry none, so one read shows
  both kinds side by side.
- The label is `bts_airport`, not `airport`, so it stays apart from air-routes' `airport`. Two models never share a label;
  the stitch joins them.

## Load

1. Start the stack and sign in, as in [CONTRIBUTING](../../CONTRIBUTING.md#quick-start).
2. Fetch and convert the data:

   ```bash
   python3 demos/bts-t100/prepare.py
   ```

   TranStats builds the file when asked, so this takes a few minutes. The zip is kept in `data/.raw`. If the Bureau changes
   its download form, save the table's zip from the TranStats page and run
   `python3 demos/bts-t100/prepare.py --source <file>`.

3. In Studio, open **Models** on the Graph, import `demos/bts-t100/model/bts-t100.linkml.yaml` as LinkML, then **Publish** it.
   A load refuses an unpublished model.
4. Load the records, nodes first:

   ```bash
   uv run --directory engine invana loads create <you>/<graph> ../demos/bts-t100/data --model UsAirTraffic --run --yes
   ```

## Join it to air-routes

Load [air-routes](../air-routes/) into the same Graph, then declare an anchor stitch from `UsAirTraffic.airport` to
`AirRoutes.airport`, on `code` = `code`. 807 of the 942 codes match. The rest are small US fields the FAA codes but IATA
does not, such as `1G4` (Peach Springs, Arizona); air-routes holds IATA airports only. The declare form reads at most 2,000
distinct values per side, and air-routes has 3,504 airports, so the form shows a lower count (495) than the 807.

## Try it

The ten services with the most passengers:

```cypher
MATCH (c:carrier)-[:operates]->(s:service)-[:departs_from]->(o:bts_airport), (s)-[:arrives_at]->(d:bts_airport)
RETURN c.name, o.code, d.code, s.passengers ORDER BY s.passengers DESC LIMIT 10
```

Carriers that fly out of Atlanta, by departures:

```cypher
MATCH (c:carrier)-[:operates]->(s:service)-[:departs_from]->(:bts_airport {code: 'ATL'})
RETURN c.name, sum(s.departures) AS departures ORDER BY departures DESC
```

## Attribution and licence

| | |
|---|---|
| Data | T-100 Segment (All Carriers), Form 41 Schedule T-100, Bureau of Transportation Statistics, US Department of Transportation |
| Source | <https://www.transtats.bts.gov/> |
| Licence | US Government work, public domain |
| Changed | Scheduled passenger service only; rows summed to one carrier and airport pair for 2025; services under 12 departures left out. Nothing else. |

The model and `prepare.py` are Invana's own.
