# Demos

Real, open datasets to load into a Graph. Nothing here is a copy of the data: each demo holds a
model and a `prepare.py` that downloads the data from its source and writes the files Invana loads.

| Demo | Model | What it is | Records | Licence |
|---|---|---|---|---|
| [air-routes](air-routes/) | `AirRoutes` | Airports, countries, continents and the flights between them | 61,394 | Apache-2.0 |
| [bts-t100](bts-t100/) | `UsAirTraffic` | Which carrier flew how many passengers between which airports in 2025 | 86,732 | Public domain |
| [world-bank](world-bank/) | `WorldIndicators` | Population, GDP, tourism and air passengers for each country, 2015 to 2024 | 26,658 | CC BY 4.0 |
| [codebase](codebase/) | `Codebase` | The apps and packages of your workspaces, what depends on what and the third-party packages they use; reads your checkouts | 737 | Your own code |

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
  R2 --> AS[Ask the assistant: it never sees the guarded figures]
  AS --> AC[Read the Graph's history]
```

| Model | Joined to `AirRoutes` on | Matches |
|---|---|---|
| `UsAirTraffic.airport` | `airport.code` (IATA) | 807 of 942 |
| `WorldIndicators.country` | `country.code` (two-letter) | 213 of 217 |

Each stitch matches the codes both sides hold, not all of them. The declare form reads at most 2,000 distinct values per
side, so for the airports it shows a lower count (495 here, since air-routes has 3,504 airports); the full overlap is
the 807.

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
   west −25, south 34, east 45, north 72 (the API takes it as `[south, west, north, east]`, so `[34, -25, 72, 45]`).
   Both models declare `geo`, so airports and countries are filtered by it. London Heathrow and France are found; Atlanta
   and the United States are not; a plan that starts at a carrier is refused as outside the World.
6. **Ask.** Put a question to the assistant, for example *look up the service 2025-DL-ATL-MCO and tell me its passengers*.
   The assistant runs in the default World, as you. It is handed the number of records and their columns, never the
   values; the records go to you in a table, and there the three guarded figures read `•••`. A board that sums
   `passengers` is refused (`plan.guarded`: it is not aggregated), while one that sums `departures` works.
7. **Read the record.** The Graph's history lists the model publishes, loads, stitches, guardrail and World changes,
   with what each was and what it became. Your own sign-ins and changes are in Settings › Audit.
8. **Indicators.** A ranked panel of countries by a 2023 reading (India, China and the United States lead population),
   a time series of one country's ten readings, and countries placed at their capitals by `geo`, all from
   `WorldIndicators`.

There is no heat map: a map places points. And there is one account throughout; the demo shows no sharing.
