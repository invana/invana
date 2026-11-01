# Invana — Graph Intelligence Platform

Structured knowledge graphs into interactive decision simulation environments.

## Talk is not a request to write

**Strict, for every session and every agent.** Most of the time Ravi is only talking — with you or with an agent.

| Rule | Detail |
|---|---|
| Talk changes no file | A question, an idea or a discussion writes nothing — no doc, spec, feature file, memory or code. Write only when Ravi asks for a write in that turn ("write it", "update X", "go ahead") |
| Stay in scope | A task changes only what it was asked for. No drive-by refactors, renames, doc tidies or fixes to unrelated problems |
| Found something? Recommend it | Anything that should change and was not asked for — a bug, a gap, a missing test, a security fix, a doc, a component — becomes one row in [`.claude/team/agents-recommendations.md`](.claude/team/agents-recommendations.md), raised with the `recommend` skill, and a line in the reply — the one write allowed without asking. Nobody works a recommendation until the product-manager takes it up as a session, a phase or a project |
| Each role writes only its own files | The product-manager writes docs and specs, never code. The coder writes code and every test, never docs or specs. The designer writes the canvas only. QA, security and the project-lead write reports. Everything else is a recommendation. The matrix is `.claude/team/TEAM.md` §1 *Edit rights*, generated from `.claude/team/edit-rights.json`; the `edit_rights` hook enforces it |

## Scope

**A feature with a spec in `docs/specs/` is governed by it; every other feature by `docs/for-developers/`** until the
product-manager migrates it. `for-developers/README.md` is the feature index; each module folder holds `spec.md` and
one file per feature. When choosing what to build:

1. **Build only what the index lists.** Anything not in `for-developers/README.md` is out of scope, even if
   `docs/system-design.md` describes it.
2. **Respect what is deliberately absent.** Every module spec and feature file ends with a
   "Not building" table. Those are explicit non-goals — do not implement them, do not scaffold for
   them, do not "while I'm here" them.
3. **Read the feature file before writing code.** It carries the user story, capabilities, journeys,
   seams, surfaces and engine shapes. If it is missing something you need, the product-manager adds it
   first — a coder raises it, never writes it.
4. **Build the columns a feature needs.** `API`, `CLI` and `Studio` are tracked separately in the
   index; a feature ships when every column it needs is ✅.
5. **Follow the slice order.** The `Slice` column ties each feature to the Delivery plan. Don't start a
   slice until the prior one's "Done when" is reproducible from a clean checkout.
6. **Don't re-scope silently.** If the scope looks wrong for the task at hand, the product-manager updates the
   feature file and the index first — then the coder implements.
7. **Use the product's words.** `docs/for-developers/terminology.md` pins them, and names the
   ones we do not use. Code, UI copy and docs follow it.

The product split of Studio (Explorer, Modeller, Agents, Projects, Datasets) is planned in `docs/products/`.

## The team

**Every new requirement, product, feature or change starts as a spec in `docs/specs/`** — before any design or code —
written by the product-manager with `/product-spec` (format: [`format.md`](.claude/skills/product-spec/format.md),
enforced by `scripts/specs/check.py`). How the team works — roles, edit rights, gates, lanes, projects, requests, when
to ask Ravi, the access model — is [`.claude/team/TEAM.md`](.claude/team/TEAM.md); every agent and collaborator follows it.

| Rule | Detail |
|---|---|
| Agents | product-manager (specs, runs the team) · project-lead (runs a project) · designer (boards) · coder (code and tests) · qa (runs tests, reviews) · security (threat models, audits) — `.claude/agents/` |
| Edit rights | Each role edits only its own files — the matrix in `TEAM.md` §1, enforced by the `edit_rights` hook |
| One path for change | Recommendation → the product-manager takes it up → docs and specs → the coder builds code and tests → QA runs them, reports and recommends |
| Gates | No design below `specified`, no code below `designed`; Ravi reviews the spec and then the boards. Breaking changes wait for Ravi |

## Architecture

- **Monorepo**: `engine/` (Python 3.14 + FastAPI) + `studio/` (React 19 + TypeScript) + `integrations/` (connector packages)
- **Distribution**: `pip install invana` (core) + `pip install invana-neo4j` (per connector) + Docker images
- **CLI**: `invana start`, `invana migrate`, `invana version`

## Stack

| Part | Stack |
|---|---|
| Engine | Python 3.14 · FastAPI + uvicorn (async) · uv · Ruff · pytest + pytest-asyncio + pytest-cov · SQLAlchemy async (SQLite dev, PostgreSQL prod) · JWT + OAuth2/SSO |
| Studio | React 19 + Vite · pnpm · TailwindCSS 4 · `@invana/design-kit` (shadcn) — use it, never reimplement · `@invana/canvas` (PixiJS 8, WebGPU + WebGL) · Zustand + TanStack Query · Biome · Vitest + Testing Library + Playwright · CodeMirror 6 |
| Integrations | `integrations/invana-{db}/` — an independent pip package each (neo4j, memgraph, arcadedb, janusgraph, neptune, tinkergraph), own `pyproject.toml`, `.venv` and tests, depending on `invana` |
| Infrastructure | GitHub Actions · pre-commit (ruff, biome, commitizen) · unified SemVer + CalVer tags · changesets · multi-target Dockerfile (engine, studio) on Docker Hub (`invana/engine`, `invana/studio`) · MkDocs Material |

## Supported graph databases

Cypher: Neo4j, Memgraph, ArcadeDB · Gremlin: JanusGraph, Amazon Neptune, TinkerGraph, ArcadeDB · Vector: a mixin for
databases with a vector index. What Invana does for its users is `README.md` › *Core features* and
`.claude/team/TEAM.md` §0.

## How to respond

**Default to sections and tables. Prose is the exception, not the format.**

| Rule | Detail |
|---|---|
| Structure | Answer in short sections with headings. Inside a section, prefer a table over sentences. |
| Length | Concise. No preamble, no recap of what was asked, no restating what a table already shows. |
| Explanations | Only when asked. Don't explain reasoning, trade-offs, or background unless the request calls for it ("why", "explain", "learn more"). |
| Prose | Use it only where a table genuinely can't carry the meaning — a real trade-off, a risk, a decision that needs a caveat. Then keep it to a line or two. |
| Design content | Once Ravi asks for a write, it belongs in the document, not the reply — write it to the feature file or module spec and point at it. Until then, the reply carries it. |
| Data shapes | Whenever describing entities, columns, endpoints, enums, or config — table it, so the structure is visible at a glance. |
| Diagrams | User flows and journeys get **mermaid** diagrams in the doc, not prose walkthroughs. |

**Frontend / user-flow questions: think in user journeys first.** Any question about Studio, UI, UX, a
screen, or a flow gets reasoned about as a journey — never as a component list.

| Step | What it means |
|---|---|
| 1. Name the actor and the goal | "As a *&lt;role&gt;*, I want *&lt;outcome&gt;*, so that *&lt;reason&gt;*" — not "add a button" |
| 2. Map the journey | Entry point → steps → decision points → exit / success state. Include the unhappy paths: empty, loading, error, permission-denied, locked. |
| 3. Draw it | A **mermaid** `flowchart` (or `sequenceDiagram` for client↔server timing) in the doc. The diagram is the spec. |
| 4. Then name the surfaces | Only now: routes, pages, components, hooks, and which API each step consumes. |
| 5. Check the seams | What does the user see *while waiting*? What survives reload? What does a member without access see? |

Journeys, surfaces and engine shapes all live in the feature's own file under
`docs/for-developers/modules/<module>/features/<feature>.md` — one place per feature, not split
by layer. What several features share lives in that module's `spec.md`.

## Design rules

**Every hi-fi design is composed from `@invana/design-kit`.** The full rules are
[design-rules.md](docs/for-developers/building-studio/design-rules.md); how a story's canvas page is drawn is the
`design-story` skill.

| Rule | Detail |
|---|---|
| Compose, don't draw | Screens and boards are `@invana/*` components only — no hand-written HTML, one-off CSS or ad-hoc colours |
| Tokens only | Colour, spacing, radius, control heights and density from `@invana/styling` tokens — never a literal `hsl()`/hex |
| Missing component → the kit first | Built in `~/Projects/invana/design-kit` with a story, then used — never inlined in a design or reimplemented in Studio |
| Board names are the map | `area.feature.surface.variant`, lower snake — the same string for the file, the frame title and its row in `the-screens.md` |
| One page per user story | `Product › Feature › <STORY-ID> Story name`, every state for Admin and Operator, only what the user sees |

## Rules

0. **Decisions live in documents.** A decision is written — by the product-manager, once Ravi asks — into the feature
   file or module spec it governs (its Decisions table, present tense, no history); a new feature gets its index row
   and its own file. There is no RFC tree.
1. **No code without complete implementation design decisions**, written down first (rule 0).
2. Always ask when in doubt.
3. make the development setup work across operating systems for seamless community developer contributions. 
4. Engine and Studio are built together, distributed flexibly (one image or separate).
5. Don't write too many tests, write few positive and negative tests, not soo many random tests.
6. Coverage target: 80% minimum for both engine and studio.
7. Don't mock the tests, unless asked, always test using graph databases.
8. Every user-facing change requires a changeset.
9. Studio uses `@invana/design-kit` for all UI components — don't create custom components unless absolutely necessary. A component Studio needs and the kit lacks is built in design-kit, with a story, not in `studio/`. The exception is a Studio-only composition of `@invana/*` and tokens, which may live in `@invana-studio/ui` under the rules of [migration-plan §4](docs/products/migration-plan.md#4-the-studio-ui-package); primitives always go to design-kit. See **Design rules**.
10. Studio uses `@invana/canvas` for all graph rendering — no PixiJS code in studio.
11. **Never commit, push or publish automatically.** Only when the current turn asks for it; an earlier ask never
    carries over, and finishing a task is not an ask.
12. **Short on columns, full on modules.** Model and column comments are one or two lines — trim the long ones in every file you touch. Module, class and method docstrings stay full: they explain usage and design (`engine/src/invana/core/telemetry/middleware.py` is the model). Code documentation stands alone — never cite a decision id (`TE3`, `(SR7)`) in code or tests. No history ([module-structure.md](docs/for-developers/module-structure.md) §5b).
13. **The backend owns every number.** Every metric Studio shows — durations, totals, counts, rates, tokens — is computed by the engine **once, when the fact settles**, stored in a column, and served by the API. Studio formats it; it never derives it (no `finished_at − started_at`, no summing step rows, no counting a list to show a total). Performance views and evals read the same stored column, so every surface shows one number. A windowed aggregate (p95 over 7 days, tokens today), a change against a prior period, a rate or a share is computed by the engine from stored columns and returned by its endpoint; a count of a list that may be paged is the API's `total`. Not covered: a count of a small list that is fully on screen (`Bound (3)`, a tab count, a selection), what the canvas draws right now, a live clock on something still running, "3m ago", and a meter's fill. The inventory and its phases are [metrics-are-stored](docs/for-developers/modules/platform/features/metrics-are-stored.md).
14. **`docs/` never names `.claude/`.** Nothing under `docs/` links to or cites a path in `.claude/` — no agent, skill, hook or team file. `docs/` describes the product; how the team builds it stays in `.claude/`.

## Hand-off at 300k tokens

Every session and sub-agent has a **300k-token** context budget unless its brief or project phase sets another. Past
it, or once compacted, hand off with the **`/handoff` skill** — budgets, the runner and the 8-hand-off limit are in it.
