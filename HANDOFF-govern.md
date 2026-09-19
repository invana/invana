# Handoff — Govern, after the record and before the enforcement

Paste the block below into a fresh session in this repo.

---

Continue the Govern work on branch `skills` (last commit: `6301c970`, which is **not** this
work — everything below is uncommitted in the working tree).

**A peer session is active on Skills** — `runtime/interpreter/loop.py`, `apps/skills/*`,
`server/skills/*`, `runtime/managers/skill_*`, `studio/src/**/skills/*`. Do not edit those, and
do not commit. See *Working alongside the peer session* at the end.

## Read first

- [`docs/for-developers/building-engine/govern-and-agents-data-model.md`](docs/for-developers/building-engine/govern-and-agents-data-model.md)
  — the ER diagram, every column, the migration order. **§ 1** is the per-artboard status table,
  **§ 8** holds two decisions still unanswered.
- [`docs/for-developers/building-studio/govern-and-agents-panels.md`](docs/for-developers/building-studio/govern-and-agents-panels.md)
  — the 16 artboards as components. **§ 6** is the build order; steps 3 and 5 are done.
- [`docs/for-developers/modules/govern/spec.md`](docs/for-developers/modules/govern/spec.md)
  — **GV1–GV23**. GV5 (deny wins), GV6 (allow intersects), GV7 (widest default) and GV23
  (closing a layer) are the four the code turns on.
- The design: [Govern, Agents and Skills](https://claude.ai/artifact/VrdrR5iKGfqsjhCouQDTbc),
  pages `Govern › Worlds`, `Govern › Guardrails`, `Govern › what a world did`, `Agents`.
- `engine/src/invana/apps/govern/rules.py` — the grammar and the three laws, in one file.
  `Effective.decide()` is the whole decision.
- `engine/src/invana/apps/govern/addressing.py` — `<layer>/<sublayer>/<name>`, `*`, `**`, and a
  `*` **inside** a segment (`graph_data/model/Deals@*`).

## What shipped

**The record.** `lenses` — one row for a world and a guardrail, separated by `kind` (GV1).
`run_touches` — the indexed projection of `task_stream`, carrying its `seq` (GV20). Migrations
`49` · `50` · `51`. Plus `agents.lens_id`, `graph_members.can_edit_guardrails`,
`graph_versions.axes`, `graphs.pools`.

**The grammar and its resolvers.** `rules.py` (deny wins, allow intersects, selectors intersect,
closed layers), `catalogue.py` (participants, resolved never stored), `validate.py` (the two
authoring refusals), `impact.py` (*saving this would change 2 of 4 worlds*), `cast.py` (innermost
wins, then checked).

**The edge.** Nine routes under `…/govern/*`, admin views, `invana govern apply | list | show`.

**Declared axes are real.** `SchemaExport.axes` exports, imports, sits inside the content hash and
survives a publish. An axis naming a property the version lacks is refused at import.

**The demo.** `demos/airways/` gained `deals/` (4,902 sponsorship agreements with `revenue` and
`contract_value`), `govern.json` (guardrails + four worlds), axes on all four models, and two
stitch rules. `invana records check demos/airways` → *4 datasets, 4 clean · 13 rules, 13 resolve*.

**Green:** 544 passed / 5 skipped, 17 golden guards, 3 import contracts, ruff clean. Two
changesets written.

## First task — run it against a live Graph, because nobody has

These paths have **never executed**:

- `invana govern apply | list | show`
- the nine `/govern/*` routes
- `CatalogueQuerySet.published_versions` — the join over `graph_models` → `graph_versions` →
  `property_key_definitions` that reads `axes`

The tests use a hand-built `Catalogue`, so the real resolver is unexercised. The last bug found
this way was a grammar hole 45 unit tests had missed — expect one or two more.

Follow `demos/airways/README.md` through step 9. Confirm:

| Check | Expected |
|---|---|
| `govern apply` | guardrails first, then four worlds, all applied |
| Re-run it | every line reads `updated`, not a unique-key refusal |
| `govern list` | *EU · H1 2026* shows `4 allow · sliced · closes graph_data` |
| `govern show --world "Price-blind"` | `excludes contract_value, revenue` |
| Edit `govern.json` to allow `third_party/api/…` in a world | **refused**, naming the guardrail `third_party/**` |
| Edit it to slice `AirRoutes` by `time` | **refused**, naming the model and the axis |
| `GET …/govern/participants?match=graph_data/model/*` | four models, each with its `axes` |

## Then, in this order

1. **Enforcement — the half that makes Govern real.** Nothing runs under a lens yet: `lens_id`
   and `lens_snapshot` are still written by nobody, and the three-grains claim in the spec is
   untested prose. Three pieces:

   | Where | What |
   |---|---|
   | Run open | `effective = agent ∩ plan ∩ todo` via `compose()`, frozen into `lens_snapshot`, never recomputed (GV8) |
   | Interpreter | check the address before dispatch · apply `egress.may_send` to the payload · `TouchManager.record()` per engagement, carrying the stream's `seq` |
   | Connector | compose `select` into the predicate · rewrite a whole-node return into the permitted projection · record both query digests |

   **Blocked on the peer session** — this is `runtime/interpreter/loop.py`. Check whether they
   have landed before starting. Flipping 14.1/14.2 from 🟡 to ✅ is exactly this and nothing else.

2. **design-kit K1–K10** (`~/Projects/invana/design-kit`) — different repo, zero conflict with the
   peer, and it unblocks every Studio screen. `LayerChip` · `AddressChip` · `RuleRow` ·
   `LayerSection` · `LensRow` · `LensChip` · `CastTable` · `SliceSummary` · `MatchPreview` ·
   `EgressList`, one story each. The table with props is panels.md § 3. **Do this instead if the
   peer is still in `loop.py`.**

3. **Studio `govern/`** — W1 · W2 · G1 read-only first, then W3 · G2 authoring. Needs 2 first, and
   `@invana/tables` installed.

4. **`LayerStrip` (K11) then R1 · R2 · R3** — needs `run_touches` to have a writer, so it needs 1.

5. **The provider split, migration `52`** — last and irreversible by design. Gated on the two
   open sign-offs below.

## Two decisions still unanswered

Both belong to migration `52`. § 8 of the data-model doc has the argument.

| # | Decision | Why it matters |
|---|---|---|
| 3 | The provider split **backfills a seeded `cast`** from the old `is_default` | Without it a Graph with providers and no cast falls to the shipped default, which may name a model it is not credentialed for — a silent change to what produces an answer |
| 4 | `max_cost_usd` → **`max_cost_usd_month`**, both read for one release | A2 puts a per-run and a per-month ceiling side by side and one of them has to be unambiguous |

Two others were answered by building: `run_touches` is a materialised projection (GV20), and
`key`+`name` are two columns (GV19).

## Working alongside the peer session

| Do not touch | Why |
|---|---|
| `runtime/interpreter/loop.py` · `runtime/services.py` · `runtime/managers/skill_*` | theirs, in flight |
| `apps/skills/**` · `server/skills/**` | theirs |
| `studio/src/**/skills/*` · `hooks/queries/useSkills.ts` · `services/api/skills.ts` | theirs |
| `apps/agents/managers/agent.py` · `server/agents/views.py` | they edited these mid-session |

**The golden files are shared state.** `uv run python -m tests.golden.update` regenerates all
three from the whole tree, so it will sweep in whatever the peer has uncommitted. Right now
`tests/golden/openapi.json` carries one of their routes (`/skills/{skill_id}/draft/tasks` and
three `SkillDraft*` schemas). That is true of the tree and harmless; just know it is there and do
not claim it.

**Never commit.** Each commit needs its own explicit ask, and sweeping in a peer session's
in-flight work is the specific thing to avoid.

## Constraints that bit

- **Bands.** `apps/` may not import `runtime/`, and `apps.agents` already imports `apps.govern` —
  so Govern imports neither. Lens usage lives in `runtime/querysets/task_run.py` and
  who-carries-a-lens in `apps/agents/querysets/agent.py`; **the edge composes them** and hands the
  evidence to the manager that holds the rule. `invana.apps.govern` sits between `skills` and
  `llm` in the `apps are acyclic` contract in `engine/pyproject.toml`.
- **Four guards per commit:** `uv run ruff check src/invana tests` · `uv run ruff format --check` ·
  `uv run lint-imports` · `uv run pytest tests/golden`.
- **Do not run `tests/explorer` or `tests/graph`** unless asked — their fixtures flush the live
  local Neo4j.
- Managers raise `core.errors`; a `routes.py` defines no function; views never commit; every new
  model gets a starlette-admin view.
