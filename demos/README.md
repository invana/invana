# Demos

Real, open datasets to load into a Graph. Nothing here is a copy of the data: each demo holds a
model and a `prepare.py` that downloads the data from its source and writes the files Invana loads.

| Demo | Model | What it is | Records | Licence |
|---|---|---|---|---|
| [air-routes](air-routes/) | `AirRoutes` | Airports, countries, continents and the flights between them | 61,394 | Apache-2.0 |
| [bts-t100](bts-t100/) | `UsAirTraffic` | Which carrier flew how many passengers between which airports in 2025 | 86,732 | Public domain |
| [world-bank](world-bank/) | `WorldIndicators` | Population, GDP, tourism and air passengers for each country, 2015 to 2024 | 26,658 | CC BY 4.0 |

Set up the stack and sign in first: [CONTRIBUTING](../CONTRIBUTING.md). Every demo's README has the same sections, and
each loads alone. They are made to sit in one Graph, side by side.

## Put them together

Three models in one Graph, joined by stitches, bounded by a World and guarded by a rule. One account throughout.

```mermaid
flowchart TD
  P[Prepare the three demos] --> L[Load each into one Graph and publish its model]
  L --> S[Declare the two anchor stitches]
  S --> G[Add the guardrail on tag commercial]
  G --> R1[Read in the default World: carriers visible, figures masked]
  R1 --> W[Create the World europe]
  W --> R2[Read in europe: only European airports and countries, no US traffic]
  R2 --> AS[Ask the assistant the same question in each World]
  AS --> AC[Open the access record]
```

| Model | Joined to `AirRoutes` on | Matches |
|---|---|---|
| `UsAirTraffic.airport` | `airport.code` (IATA) | 807 of 942 |
| `WorldIndicators.country` | `country.code` (two-letter) | 213 of 217 |

Each stitch matches the codes both sides hold, not all of them; the declare form shows the count as it is.

1. **Prepare** the three:

   ```bash
   python3 demos/air-routes/prepare.py
   python3 demos/world-bank/prepare.py
   python3 demos/bts-t100/prepare.py
   ```

2. **Load** each into one Graph on your Cypher connection: import its model as LinkML in **Models**, **Publish** it, then
   load its `data/` folder with `invana loads create`. The three READMEs have the exact commands. A re-load merges on
   the key rather than duplicating.
3. **Stitch.** Declare an anchor stitch from `UsAirTraffic.airport` to `AirRoutes.airport` on `code` = `code`, and one
   from `WorldIndicators.country` to `AirRoutes.country` on `code` = `code`. Then one plan can start at a carrier's
   service and reach an airport's routes.
4. **Guard.** Add a `masked` guardrail on the target `tag:commercial`. It holds `seats`, `passengers` and `freight`
   on every read, in every World. This data is public; the guardrail shows how you would hold figures back if it were not.
   A read now shows `departures` and `distance` as they are, and the three tagged figures as `•••`.
5. **Bound.** Create a World `europe` that sees `AirRoutes` and `WorldIndicators` and not `UsAirTraffic`, with the box
   west −25, south 34, east 45, north 72. Both models declare `geo`, so airports and countries are filtered by it. A US
   airport is not found in it, and `UsAirTraffic` is unknown.
6. **Ask.** Put the same question to the assistant in the default World and in `europe`, for example *which carriers
   fly out of Atlanta, and how many passengers do they carry?* In the default World it names the carriers and cannot
   state the passengers. In `europe` it has no such data.
7. **Read the record.** The guardrail and the World are in the access record.
8. **Indicators.** A ranking of countries by population or GDP, a time series of one country's readings, and a map of
   countries at their capitals, all from `WorldIndicators`.

There is no heat map: a map places points. And there is one account throughout; the demo shows no sharing.
