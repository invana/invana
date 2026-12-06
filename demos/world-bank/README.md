# World Bank indicators

Countries and five World Bank indicators for each, year by year: population, GDP, GDP per capita, tourist arrivals and
air passengers carried. Nothing is stored here: [`prepare.py`](prepare.py) reads the Bank's API and writes the files
Invana loads.

## At a glance

| | |
|---|---|
| Shows | A second model beside [air-routes](../air-routes/), joined to it on the country code; rankings, time series and a map of countries |
| Needs | The dev stack running and you signed in ([CONTRIBUTING](../../CONTRIBUTING.md)), a Cypher graph database |
| Size | 26,658 records as of 2026-11-11: 8,812 readings, 217 countries, 5 indicators, and 17,624 edges |
| Source | [World Development Indicators](https://data.worldbank.org/), through <https://api.worldbank.org/v2/> |
| Licence | CC BY 4.0 |

## What you end up with

```mermaid
flowchart LR
    C[country] -->|has_reading| R[reading]
    R -->|for_indicator| I[indicator]
```

## Contents

| Path | What it is | Format |
|---|---|---|
| [`model/world-bank.linkml.yaml`](model/world-bank.linkml.yaml) | The model `WorldIndicators`: 3 node types, 2 edge types | LinkML |
| [`prepare.py`](prepare.py) | Reads the API and writes `data/` | Python, standard library only |
| `data/` | Written by `prepare.py`, not committed: one CSV per type | CSV |

| Type | Kind | Key | Records |
|---|---|---|---|
| `country` | node, label `wb_country` | `code` (two-letter) | 217 |
| `indicator` | node | `code` | 5 |
| `reading` | node | `id` | 8,812 |
| `has_reading` | edge, country to reading | none | 8,812 |
| `for_indicator` | edge, reading to indicator | none | 8,812 |

- A reading is one indicator for one country in one year, 2015 to 2024. A country with no value for a year has no
  reading for it; nothing is filled in.
- The label is `wb_country`, not `country`, so it stays apart from air-routes' `country`. Two models never share a
  label; the [stitch](#join-it-to-air-routes) joins them.
- A country sits at its capital: `lat` and `lon` are the capital's, and the model's `geo` places it on a map.

| Indicator | Code | Unit |
|---|---|---|
| Population, total | `SP.POP.TOTL` | people |
| GDP | `NY.GDP.MKTP.CD` | US dollars |
| GDP per capita | `NY.GDP.PCAP.CD` | US dollars per person |
| International tourism, number of arrivals | `ST.INT.ARVL` | arrivals |
| Air transport, passengers carried | `IS.AIR.PSGR` | passengers |

The Bank revises its data, so the counts are *as of* the date `prepare.py` prints on its last line.

## Load

1. Start the stack and sign in, as in [CONTRIBUTING](../../CONTRIBUTING.md#quick-start).
2. Fetch and convert the data:

   ```bash
   python3 demos/world-bank/prepare.py
   ```

3. In Studio, open **Models** on the Graph, import `demos/world-bank/model/world-bank.linkml.yaml` as LinkML, then
   **Publish** it. A load refuses an unpublished model.
4. Load the records, nodes first:

   ```bash
   uv run --directory engine invana loads create <you>/<graph> ../demos/world-bank/data --model WorldIndicators --run --yes
   ```

## Join it to air-routes

Load [air-routes](../air-routes/) into the same Graph, then declare an anchor stitch from `WorldIndicators.country` to
`AirRoutes.country`, on `code` = `code`. The declare form shows how many codes match: 213 of the 217 here. The four
that do not are the same place coded differently, for example the United Kingdom is `GB` here and `UK` in air-routes,
and Kosovo is `XK` here and `KS` there. The stitch is exact, and the README of the walkthrough in
[demos](../README.md#put-them-together) says what it joins next.

## Try it

The ten most populous countries in 2023:

```cypher
MATCH (c:wb_country)-[:has_reading]->(r:reading)-[:for_indicator]->(:indicator {code: 'SP.POP.TOTL'})
WHERE r.year = 2023
RETURN c.name, r.value ORDER BY r.value DESC LIMIT 10
```

One country's GDP over the years:

```cypher
MATCH (:wb_country {code: 'IN'})-[:has_reading]->(r:reading)-[:for_indicator]->(:indicator {code: 'NY.GDP.MKTP.CD'})
RETURN r.year, r.value ORDER BY r.year
```

## Attribution and licence

| | |
|---|---|
| Data | World Development Indicators, The World Bank |
| Source | <https://api.worldbank.org/v2/> |
| Licence | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Changed | Aggregates (`World`, `Euro area` and the like) left out; a reading's country translated from a three-letter to a two-letter code; years 2015 to 2024; five indicators. Nothing else. |

The model and `prepare.py` are Invana's own.
