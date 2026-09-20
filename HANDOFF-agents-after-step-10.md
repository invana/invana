Continue the Govern/Agents work. **Step 10 is done and committed at `e102b2c2`** on branch
`skills` — Studio-and-engine, nothing pushed. A live peer session shares this tree (skills · rules ·
boards/reports: `runtime/schemas.py`, `apps/work/schemas.py`, `TasksPanel.tsx`, the four dashboards,
`types/work.ts`, `GraphDetailPage.tsx`) **and commits into it mid-session**. Do not commit without
an explicit ask in the current turn, and if asked, stage **paths you touched**, never `git add -A`.

## Read first

- [`docs/for-developers/building-studio/govern-and-agents-panels.md`](docs/for-developers/building-studio/govern-and-agents-panels.md)
  § 6 — **every step is ✅.** Its subsection *"What step 10 found"* is the one to read: three things
  the engine owed A1 that `tsc` could not see.
- [`docs/for-developers/modules/agents/features/the-roster.md`](docs/for-developers/modules/agents/features/the-roster.md)
  — **RO7–RO11 are new.** RO7 (*a bound that is not composed is not a bound*) is the one that
  changed the runtime.
- [`docs/for-developers/modules/agents/features/providers-and-models.md`](docs/for-developers/modules/agents/features/providers-and-models.md)
  — **PM17 is new**, and there is an **uncommitted ⚠ row in its Seams table** — the one open below.
- [`docs/for-developers/the-screens.md`](docs/for-developers/the-screens.md) — A1 · A2 · A5 · A6 are
  ✅ on both columns. **A4 is the only 🟡 left in that block.**

## What last session did

**Agents is a stacked panel** — `Roster` over `LLMs`, the same grammar Govern's two drawers use
(PM6 · G29). `?panel=agents&drawer=roster|llms`, `&agent=` and `&provider=` as the drill-ins, and
`?panel=llms` is an **alias onto the panel** rather than a section. `AgentsPanel.tsx` (717 lines) is
now `RosterDrawer.tsx`; `LLMsPanel.tsx` (733 lines) is gone, replaced by `LlmsDrawer` ·
`ProviderDetail` · `ProviderForm`. `setSection(s, t)` names a **drawer** where the section is
stacked and a tab where it is not, which is how the setup step reaches `Agents › LLMs`.

**The engine owed A1 three things, and the build was green through all of them.**

| Owed | Was | Is |
|---|---|---|
| the third bound over HTTP | `agents.lens_id` since `49`, read and written by **nothing** | `AgentRead.lens_id` + `lens_name`; `AgentCreate`/`AgentUpdate.lens_id` by **set-ness**; `agent.lens_set` |
| that bound **in force** | `freeze_lens` composed the guardrails and the asker's pick, never the agent's own world | it composes on every run the agent opens (RO7) |
| ranks at add | the backfill seeded them; `POST …/{id}/models` wrote `{}` | derived from the published rate in `LLMEndpointManager` (PM17) |

A fourth landed with them: `AgentListResponse.spend_this_month`, a `{agent_id: usd}` sidecar over
the **calendar month** on `ix_task_runs_agent_started` — one grouped read for the whole roster.

*A bound that is not composed is not a bound.* Drawing `lens_id` on a row without the middle line of
that table would have claimed a narrowing no run would have honoured.

**Where things live now** — `studio/src/pages/graphs-detail/features/agents/`: `AgentsStackPanel` ·
`RosterDrawer` · `AgentDetail` · `CeilingsTable` · `LlmsDrawer` · `ProviderDetail` · `ProviderForm` ·
`PoolsTable` (rendered by `graph-settings/ConcurrencyFields`, **not** a page kind), plus
`shell/useAgentsPanel.ts`.

## The one open the last session opened and did not close

**Renaming an endpoint moves its address and rewrites nothing.** The `name` *is* the address segment
(PM10), `PATCH …/llm/{id}` checks only for a name clash, and every rule and cast naming
`llm/<old>/<model>` is left pointing at a participant that no longer exists — **the exact widening
migration `53` went to the trouble of rewriting addresses to prevent**. `ProviderForm`'s Edit path
now puts that field in front of a person, so the hole is reachable from the UI.

It is written into `providers-and-models.md`'s Seams table as a ⚠ row with the three ways out —
**refuse while a lens names it** (cheapest, and it reads like PM11), rewrite on rename, or make
`name` immutable. **That doc edit is uncommitted on purpose**: decide the seam, then commit the
decision with the code that implements it.

## The state of the tree

| | |
|---|---|
| Branch | `skills` — the peer's branch name, still worth resolving before anything is pushed |
| HEAD | `e102b2c2` · **nothing pushed** |
| Mine, uncommitted | one doc line — the ⚠ rename seam above |
| Everything else uncommitted | **the peer's**: boards/reports (`FrozenBoardPage`, `versionId`, `DeclaredBoardContext`) and rules-on-steps (`OfferedRule`, `rules_offered`/`rules_cited`) |

**Their in-flight work currently breaks three gates**, and all three were green before it landed:
`lint-imports` (`invana.apps.work.schemas -> invana.runtime.schemas`, a new upward band import),
`tsc` (`TasksPanel.tsx` — `onOpenRule`), and one `biome` format in `GraphDetailPage.tsx`. **Leave
them alone.** To judge your own work, run pre-commit on a staged tree — it stashes the unstaged
changes, which is how `e102b2c2` was verified clean.

**Golden files are shared state and the peer edits them.** `tests.golden.update` rewrites all three
from the whole tree, so a regeneration today bakes in their `OfferedRule` schema. `e102b2c2` staged
**only the four openapi hunks that were mine**, by filtering the diff into the index — same for
`types/work.ts`, `GraphDetailPage.tsx` and `graph-detail-page.md`. The rule is unchanged:
`git diff HEAD -- <golden>` before staging, regenerate *after* a peer commit, never before.

## Green, as of `e102b2c2`

| Gate | Result |
|---|---|
| `pytest tests` (minus `explorer`/`graph`) | **615 passed**, 5 skipped (608 → 615) |
| `ruff check` · `ruff format --check` · `lint-imports` · `tests/golden` | clean **on the staged tree** — pre-commit ran them at commit time |
| studio `tsc -b --noEmit` · `biome check src/` · `build` | clean for every file in the commit |
| studio e2e | 7 passed with `E2E_GRAPH_PATH=/u/admin/airways` |

## What is worth doing next

Ranked, rather than listed.

| # | Next | The call |
|---|---|---|
| 1 | **The rename seam above** | one refusal, one test, one Decisions row. It is the only thing step 10 left reachable and wrong |
| 2 | **A4 `AgentLifecycle` — the last 🟡 in the A block** | retire has a preview naming its open tasks; **pause has none**, and pausing blocks the same tasks. `useRetirePreviewQuery` needs a pause twin |
| 3 | **`53`'s down path has never been run** | the scratch-DB harness in `tests/golden/test_provider_split.py` could round-trip it in ~15 lines — or state the down path is documentation, not a supported operation |
| 4 | **The executed query's text is nowhere** — only its digest | record `executed` beside its digest, or say in SR/GV that the citation is the **generated** query and the digests are the proof. [GV20] wants a past answer reconstructible |
| 5 | **`applied.select` is never written under a GV33 world** | carry the compiled slice onto the touch, or delete `StepTouchPanel`'s dead `SliceSummary` branch and say the binding is all a reader gets |
| 6 | **R4 compares addresses only** | diff `applied` too, or keep compare about *what was engaged* and point at the worlds |
| 7 | **`rows_available` is not written** | pay the second graph query on every governed read, or delete the column and the W1 sentence |
| 8 | **CLI is 🟡 on 14.1 · 14.2** | `invana govern touches --run <id>` is the missing verb |
| 9 | **A closed-layer refusal names no rule** — observed live, `rule_matched: None` | name the world in the refusal, or accept `why` and say so in GR4 |
| 10 | **11 stale `model_links` rows** on `admin/airways` · **a republish orphans its stitches** | both are truths about republishing; the second has a product decision in it |

**Closed since the last handoff:** unmaintained `capabilities` ranks — PM17. **Not an open item:**
`cost_usd` being `null` on every LLM touch is OB4 working — the demo endpoint is a subscription.
**Do not scaffold** for `third_party` · `cache` · `human` · `heavy`: each lands with whatever first
engages it.

## How to look at it

The Graph is **`admin/airways`**, owned by `admin`, id `ed0771fe-f940-48f0-941d-c34df26ef543`.
Connection `bolt://host.docker.internal:7687` — resolves **inside** the container, not on the host.
9,160 nodes · 68,989 edges · 13 stitches. `global` is at **`2.0.0`**. The dev database **is**
migrated (`53`), and the Graph has one endpoint — `claude_agent_sdk`, an `oauth_token` subscription
— offering one model, cast by nothing.

**Two seams this stack cannot exercise**, both that subscription and both OB4 working rather than
gaps: no `cost_usd` on any touch, so the roster's spend meter only ever draws its *nothing priced
this month* branch; and no published per-token rate, so every model added here ranks at the middle.
An api-key endpoint exercises both.

### Driving an authenticated browser — still the unlock

**Do not try to mint a token.** `studio/e2e/auth.setup.ts` signs in through the login form and saves
`storageState`, so any spec in the `chromium` project runs fully authenticated against the real
engine.

```bash
cd studio
cat > e2e/tmp-<yours>.spec.ts <<'TS'
  // test("…", async ({ page }) => { await page.goto("/u/admin/airways?panel=agents"); … })
TS
pnpm exec playwright test e2e/tmp-<yours>.spec.ts --reporter=list
rm -f e2e/tmp-<yours>.spec.ts && rm -rf test-results
```

- **`E2E_GRAPH_PATH=/u/admin/airways`** for the existing specs: `e2e/explorer.ts` defaults to
  `/u/admin/air-routes-graph`, which this stack does not have, so a plain `pnpm test:e2e` fails six
  specs on *NO CONNECTION* and none of it is a regression.
- Name your file so it cannot collide with the peer's `zz-*.spec.ts`.
- Use **`:8300`** (the container). Engine CORS allows `:8300` only.
- **Press `Escape` first**: the setup checklist overlays `mainSection` and eats the first click.
- A roster row's accessible name is the **whole row**, so `getByRole("button", {name: /^Explorer/})`
  selects it and the footer's `Open` drills in — scope that to `getByTestId("roster")`, because the
  onboarding button is also called *Open*.
- `?page=run:<id>` does **not** open a board. A run opens through `?panel=runs&run=<id>` → `More`.

### Everything else

- **Engine** hot reloads: the repo is bind-mounted at `/app`, so Python changes need no rebuild.
- **The CLI runs in the container:**
  `docker exec -w /app -e INVANA_TELEMETRY_ENABLED=false invana-engine engine/.venv/bin/invana …`
- **Drive resolvers in-process** — write a script, `docker cp` it in (a heredoc over
  `python /dev/stdin` silently produces nothing), then `docker exec -w /app/engine invana-engine
  python /tmp/x.py`. A bare script needs every ORM model imported or mappers fail on
  `Agent.skill_bindings`; copy the import list from `core/migrations/env.py`.
- **Postgres:** `docker exec invana-postgres psql -U invana_user -d invana_db`. `run_touches.seq`
  collides across runs — always filter by `run_id`.
- **Credentials:** `admin` / `change_me_please`.

### Reloading the demo data

Loading/wiping demo data is authorized during this phase. Reload from `demos/airways`, never
hand-write fixtures.

```bash
inv() { docker exec -w /app -e INVANA_TELEMETRY_ENABLED=false \
          invana-engine engine/.venv/bin/invana "$@"; }

inv records check demos/airways                 # no Graph, no DB needed
inv records import --graph admin/airways --name news-articles --model NewsArticles --path demos/airways/news-articles
inv records import --graph admin/airways --name twitter       --model Twitter      --path demos/airways/twitter
inv records import --graph admin/airways --name deals         --model Deals        --path demos/airways/deals
inv records import --graph admin/airways --name air-routes    --model AirRoutes    --path demos/airways/air-routes   # ~61k, slowest
inv stitches apply  --graph admin/airways --file demos/airways/stitches.json
inv stitches commit --graph admin/airways
inv govern  apply   --graph admin/airways --file demos/airways/govern.json
```

Then **re-introspect**, or a run grounds on a stale schema.

## Constraints that bit

- **A column, a read and a composition are three pieces of work**, and only the last makes the first
  two true. `tsc` sees none of them.
- **Golden files are shared state**, and the peer commits into them. Filter the diff into the index.
- **`cast` is a reserved SQL word.** Quote it in every raw statement.
- **`apps/llm` sits *above* `apps/llm_providers`** in the acyclic contract, so deriving a model's
  ranks from `pricing.py` had to live in Govern — which is where `shipped_cast`, the ranks' only
  reader, already is.
- **`@invana/tables`' `DataTable` draws a column chooser by default.** `enableColumnVisibility={false}`
  in a 420px drawer.
- **A drawer's controls go in `headerActions`, never in the title** — `PanelStack` renders the title
  inside the collapse button, so a control there is a button inside a button.
- **An `AgentUpdate` field read by None-ness cannot express *clear it*.** `lens_id` reads
  `model_fields_set`, which is what makes *Everything* a choice rather than an omission.
- **Four guards per commit**, run by hand from `engine/` — pre-commit reports *(no files to check)*
  from the repo root: `uv run ruff check src/invana tests` · `uv run ruff format --check` ·
  `uv run lint-imports` · `uv run pytest tests/golden`.
- **Do not run `tests/explorer` or `tests/graph`** unless asked — their fixtures flush the live
  Neo4j. If something does, reload from `demos/airways`.
- Managers raise `core.errors`; a `routes.py` defines no function; views never commit.
