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

**The active scope is `docs/for-developers/`.** Its `README.md` is the authoritative feature index;
each module folder holds `spec.md` and one file per feature. When choosing what to build:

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

## Product specs and the team of agents

**Every new requirement, product, feature or change to what Invana does starts as a spec in `docs/specs/`** — before
any design or code. Run `/product-spec` in any session, or `claude --agent product-manager`; a story is drawn with `/design-story` or the designer. Specs are written only from the
templates; the format is [`.claude/skills/product-spec/format.md`](.claude/skills/product-spec/format.md) and
`python3 scripts/specs/check.py` (a pre-commit hook) enforces it. Features already in `for-developers/` keep governing
code until the product-manager migrates them; a migrated feature's spec then governs.

How the team works — owners, gates, how roles ask each other, when to ask Ravi, the access model — is
[`.claude/team/TEAM.md`](.claude/team/TEAM.md). Every agent and every collaborator follows it.

| Agent | Owns | Reads | Writes |
|---|---|---|---|
| **product-manager** · Opus | What and why: products, features, user stories, acceptance criteria, journeys; creates a project when asked — and runs the team, as the session | `docs/specs/` · `docs/products/` · `for-developers/` | `docs/` (specs, feature files, indexes) · `.claude/team/projects/` · a recommendation's priority — never code |
| **project-lead** · Sonnet | Getting a project done: starts and watches `/run-project`, triages blocked phases, batches questions — as the session | The project, its Log, reports, the runner log | The project's *Questions for Ravi* · reports · recommendations |
| **designer** · Opus | How it looks: the boards a spec names, from `@invana/design-kit` only; a new or changed component is a request, Ravi's call | The story's spec and the design language | The canvas only — no file in the repo; everything else is a recommendation |
| **coder** · Opus | How it is built: engine, Studio and approved design-kit components | The spec's stories and criteria, the feature file's engine shapes | Code, every test (unit and end to end, engine and Studio), evals, changesets — never docs or specs |
| **security** · Opus | That it is safe: threat models for sensitive specs, change and release audits, open-source SAST · SCA · secrets · DAST · LLM red-team, a fix recommended per finding | Specs, the change, the built images | Reports and recommendations only — never code, specs or boards |
| **qa** · Sonnet | That it works and is right: pass 1 tests (backend, frontend, end to end), evals, code review; pass 2 design QA | Every acceptance criterion, the change, the boards | Reports and recommendations only — never code, tests or docs |

| Rule | Detail |
|---|---|
| Spec first | No design for a story below `specified`; no code for a story below `designed` |
| Ravi reviews twice | The full spec before design (→ `specified`), the boards before code (→ `designed`). The spec names every board; the designer draws them |
| Two lanes | A fix that restores existing criteria and boards goes straight to the coder; anything that changes a criterion, board or access takes the full flow (`.claude/team/TEAM.md` §2) |
| Criteria are the contract | The coder builds them, QA proves each one by its ID (`MO-17.2`) and reviews the code and screens against them |
| Projects | Multi-phase work is a project in `.claude/team/projects/<name>/project.md` — the PM writes it, Ravi approves it, the project-lead runs it with `/run-project` (one fresh session per phase step, hand-off at 300k), `/project-dashboard` shows it |
| Breaking changes are asked | Changing a designed story's criteria, removing a story, reversing a decision or moving a feature waits for Ravi |
| One standard for everyone | Specs are written only by the product-manager through `/product-spec`, stories drawn only by the designer through `/design-story`; anyone else — person or agent — recommends |
| One path for change | Recommendation → the product-manager prioritises it and takes it up → updates the docs and specs → the coder builds the code and its tests → QA runs them, reports and recommends |

## Architecture

- **Monorepo**: `engine/` (Python 3.14 + FastAPI) + `studio/` (React 19 + TypeScript) + `integrations/` (connector packages)
- **Distribution**: `pip install invana` (core) + `pip install invana-neo4j` (per connector) + Docker images
- **CLI**: `invana start`, `invana migrate`, `invana version`

## Stack

### Engine (Python)
- **Framework**: FastAPI + uvicorn (async)
- **Package manager**: uv
- **Linting**: Ruff
- **Testing**: pytest + pytest-asyncio + pytest-cov
- **App state DB**: SQLAlchemy async (SQLite dev / PostgreSQL prod)
- **Auth**: JWT + OAuth2/SSO

### Studio (TypeScript/React)
- **Framework**: React 19 + Vite
- **Package manager**: pnpm
- **Styling**: TailwindCSS 4
- **UI components**: `@invana/design-kit` (TailwindCSS 4 + shadcn) — use existing components, don't reimplement
- **Graph rendering**: `@invana/canvas` (PixiJS 8, WebGPU + WebGL)
- **State**: Zustand (client) + TanStack Query (server)
- **Linting**: Biome
- **Testing**: Vitest + Testing Library + Playwright
- **Query editor**: CodeMirror 6

### Integrations (Python — separate packages)
- **Pattern**: `integrations/invana-{db}/` — each is an independent pip package
- **Packages**: invana-neo4j, invana-memgraph, invana-arcadedb, invana-janusgraph, invana-neptune, invana-tinkergraph
- **Each has**: own `pyproject.toml`, `.venv`, deps, tests
- **Depends on**: `invana` (engine core)

### Infrastructure
- **CI**: GitHub Actions
- **Pre-commit**: pre-commit (ruff + biome + commitizen)
- **Versioning**: Unified SemVer + CalVer release tags
- **Changesets**: For changelog and version bumps
- **Docker**: Multi-target Dockerfile (engine | studio)
- **Docs**: MkDocs Material
- **Registry**: Docker Hub (invana/engine, invana/studio)

## Supported Graph Databases
- **Cypher**: Neo4j, Memgraph, ArcadeDB
- **Gremlin**: JanusGraph, Amazon Neptune, TinkerGraph, ArcadeDB
- **Vector**: Mixin for DBs with vector index support

## Key Features
1. **Curated Context** — Turn scattered data into curated context: connectors ingest from heterogeneous sources, stitching binds them under a shared ontology, producing a queryable knowledge graph agents can reason over.
2. **Explainability** — No hallucinations. Every answer is grounded in the mission's knowledge graph and traceable through LLM → query → record → dataset. When the graph can't answer, the system says so.
3. **Graph Modelling** — Ontology, semantics, schema versioning, constraints
4. **Query Engine** — High-performance async, Cypher + Gremlin, connection pooling
5. **Visualization** — PixiJS 8 with WebGPU, handles 100K+ nodes at 60fps
6. **Simulation** — Game theory, hypothesis testing, parameter sweeps, rule engine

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

**Every hi-fi design is composed from `@invana/design-kit`.** Designs and code share one component
set, so a screen that can be drawn can be built, and a screen that cannot be built cannot be drawn.

| Rule | Detail |
|---|---|
| Compose, don't draw | A hi-fi screen is `@invana/ui` + `@invana/forms` + `@invana/tables` + `@invana/themes` + `@invana/canvas` components. No hand-written HTML with inline styles, no one-off CSS, no ad-hoc colours. |
| Tokens only | Colour, spacing, radius and control heights come from `@invana/styling` tokens (`--primary`, `--muted-foreground`, `--border`, `--success`, …). Never a literal `hsl()`/hex in a design or in Studio. |
| Missing component → build it in the kit first | If a design needs something the kit does not have, add it to `~/Projects/invana/design-kit` **with a story**, then use it. Never inline it into the design and never reimplement it in Studio. The one exception: a composition built **exclusively for Studio** from `@invana/*` and tokens may live in `@invana-studio/ui`, under the rules of [migration-plan §4](docs/products/migration-plan.md#4-the-studio-ui-package). Primitives still go to `design-kit` with a story. |
| Three repos, one direction | `design-kit` (`~/Projects/invana/design-kit`) → `canvas` (`~/Projects/invana/canvas`) → `invana` (here). `@invana/canvas-ui` peer-depends on `@invana/ui`; nothing depends back up. A component belongs in the **lowest layer that can own it** — if canvas-ui invents something general, promote it down into `@invana/ui` and have canvas-ui consume it. |
| Where it goes | shadcn-style primitive → `design-kit/packages/ui/src/components/ui/`. Composition of primitives, **including Invana-domain ones** (emissions, citations, charts) → `ui-extended/`. Form field → `@invana/forms`. Needs an external JS library (editor, uploader, heavy picker) → its own package. Anything bound to canvas state (toolbars, layers, minimap, context menus, canvas status bar) → `@invana/canvas-ui` — **check there before building it**, it already ships most canvas chrome. |
| Density is a token, not a prop | `@invana/styling` ships `data-density="compact"`; Studio and the board set it on the root. Components read `--control-h*` / `--font-size-*` — never a hard-coded `h-8`/`h-9`, never a `size="xs"` at every call site. |
| One story per file | `apps/storybook/stories/…` — one exported story per `*.stories.tsx`, folder mirroring `packages/ui/src/components/`. A new component without a story is not done. Whole *screens* are not stories — they live on the board. |
| A story adds no classes | A story composes **default** kit components — `<Eyebrow>`, `<SectionHeader>`, `<PropertyList>` — never a raw `<h4 className="…">` or a `<div>` dressed with utilities. The one exception is a story whose subject *is* `className` passthrough, and its name says so. **Match the job, not the tag**: a small muted label is `Eyebrow`, not `TypographyH4` (which is `text-xl`). A story that needs classes is a gap in the kit — build the component there. |
| Type ladder | Three rungs, and the root is the only dial: `text-base` · `text-sm` · `text-xs` = **13 / 12 / 11** at the 13px root. Default text declares **no size**; `text-sm` is deliberately subordinate, `text-xs` is genuinely small and rare. There is no `text-meta` — it was retired as a fourth name over a second size. |
| The board | `.design/board/` is the hi-fi board: React artboards composed only from `@invana/*`, compiled by `build.mjs` into one self-contained HTML file, published as the Artifact `invana-hifi-with-design-kit`. The build fails on a raw `hsl(`, a hex colour, a `style={{}}` literal, or any element outside `@invana/*`. |
| The map | `docs/for-developers/building-studio/design-kit-coverage.md` is the authoritative board element → design-kit component map, the decisions, and the build order. The product-manager updates it whenever a component ships or an artboard changes. |
| The screen index | `docs/for-developers/the-screens.md` lists all 42 hi-fi artboards with their status — is the screen built, is it on the kit, which feature it draws. **The product-manager flips a row the moment a screen ships.** It is to screens what `for-developers/README.md` is to features. |
| The shell | `docs/for-developers/building-studio/the-shell.md` — one `AppLayoutV2`, and `mainSection` is `Workbook` (the open boards, `keepMounted`). Reference: `canvas-ui/apps/AppLayoutV2` in the canvas Storybook. Every screen fills its regions; no screen builds a layout. |
| How Studio is built | `docs/for-developers/building-studio/` — `code-shape.md` (feature modules, deletion lists, routing, guardrails) and `refactor-plan.md` (the phases, the ui/canvas-ui substitution tables, how a move is made safely). |
| **A canvas is one page per user story** | Every design canvas is one canvas per product, **one page per user story**, named `Product › Feature › <STORY-ID> Story name` — *Modeller › Load data into a kind › MO-17 Pick where the data comes from*. The story's `#### Who can`, `#### Flow` and `#### Screens` are the page's brief (`.claude/agents/designer.md`). Never one page per batch, per layer or per screen size |
| **A page carries the whole story** | Every flow branch and state of that story lives on its page, for both lenses — the primary path · each drill-in · the decision the agent brings · **every refusal, with the reason it names** · first use, empty after a filter, loading, failed and no access, as Admin and as Operator. A story drawn only on its happy path is not drawn — but a *state* is drawn **as the UI shows it**, never as a table explaining it. The story's tables live in its feature file, not on the artboard |
| **An artboard draws only what the user sees** | No annotation cards, no "what this decided and why" panels, no rationale lines, no decision-id callouts. If it would not render in Studio for a real person, it does not go on the artboard. **Every note belongs in the feature file** — that is what `docs/for-developers/` is for, and a reviewer reads the two side by side. Copy a user would actually read (an empty state's instruction, a refusal's reason, a confirm card's consequences) **is** UI and stays. |
| **An artboard is named for what it draws, and the name is the map** | `area.feature.surface.variant`, lower snake, dots for depth — `library.plans.list` · `library.plans.detail.overview` · `library.plans.detail.flow_canvas` · `library.plans.detail.flow_canvas.edit` · `library.plans.detail.flow_canvas.complex_variant1`. The **file** is that name (`library.plans.detail.overview.dc.html`) and so is the **frame title**, so an artboard, a row in `the-screens.md` and a Surfaces row in the feature file are all reachable from one string. A variant is a **deeper name, never a new surface**: two readings of one screen are `x` and `x.variant`, which is what keeps the count down. If you cannot name it this way, it is not a variant — it is a screen you have not justified. **Every board also carries one line saying what it draws**, and that line is the same string in three places: the artboard's `<title>`, its frame title in `canvas.json`, and its row in `the-screens.md`. Generate all three from one place; two descriptions of one board is a drift waiting to happen. The frame strip is canvas chrome, outside the artboard, so the line there is not a note *on* the design. |
| **A row is a name prefix** | The canvas lays out **one row per prefix**, the parent leftmost and its variants to its right: `…flow_canvas` then `…flow_canvas.complex_variant1` then `…complex_variant2`. Columns are an accident of how many variants a surface has, never a layer or a batch. |
| Where a canvas is built | `.design/canvas-<name>/` — Python generators over the shared kit (`_kit · _ui · _bpanel · _dash · _flow`, and `canvas-govern/_gov.py` for the governance vocabulary: the layer strip, participant addresses, world and rule rows). **Reuse the kit; never hand-write an artboard's HTML.** `.design/` is gitignored, so the canvas is the source and the generators are the build. |
| Canvas mechanics | Artboards are 1440×900 on the shell contract (rail + 420px `leftSection` + `mainSection`), tokens only. Each `.dc.html` carries the `data-dc-script` block with `$preview: {width: 1440, height: 900}` — without it the frame is served clipped. In `project/canvas.json`, `boards` and `order` are keyed by the **bare filename** (`Main.dc.html`, not `project/Main.dc.html`), 80px between frames in a row, one `title1` note per page. |
| The canvases | `docs/for-developers/the-screens.md` § *The design canvases* lists every canvas, what it draws and whether it supersedes another. A canvas nothing cites is a decision nobody made. |
| Journeys still lead | The journey-first process above is unchanged. Naming design-kit components is step 4 (*name the surfaces*), not step 1. |

## Rules

0. **Every design decision lands in a document — once Ravi asks to record it.** `docs/for-developers/` is the record, chat is not; but a decision talked through in conversation is written into its feature file or module spec only when Ravi asks for the write (*Talk is not a request to write*).
1. Don't write code without complete implementation design decisions. The product-manager writes them down first:
   - **A decision about an existing feature** goes in that feature's file, in its Decisions table —
     stated in present tense, with no history of what it replaced.
   - **A decision spanning a module** goes in that module's `spec.md`, under Cross-feature decisions.
   - **A new feature** gets a row in `for-developers/README.md` and its own file, before any code.
   - There is no RFC tree. A decision belongs to the feature or module it governs, stated in present
     tense; the argument that produced it is not kept.
2. Always ask when in doubt.
3. make the development setup work across operating systems for seamless community developer contributions. 
4. Engine and Studio are built together, distributed flexibly (one image or separate).
5. Don't write too many tests, write few positive and negative tests, not soo many random tests.
6. Coverage target: 80% minimum for both engine and studio.
7. Don't mock the tests, unless asked, always test using graph databases.
8. Every user-facing change requires a changeset.
9. Studio uses `@invana/design-kit` for all UI components — don't create custom components unless absolutely necessary. A component Studio needs and the kit lacks is built in design-kit, with a story, not in `studio/`. The exception is a Studio-only composition of `@invana/*` and tokens, which may live in `@invana-studio/ui` under the rules of [migration-plan §4](docs/products/migration-plan.md#4-the-studio-ui-package); primitives always go to design-kit. See **Design rules**.
10. Studio uses `@invana/canvas` for all graph rendering — no PixiJS code in studio.
11. **Never commit automatically.** Only run `git commit` when the user has explicitly asked for it in the current turn (e.g. "commit", "commit the changes"). Finishing a task is not implicit approval to commit — leave changes staged or unstaged and let the user decide. This rule applies even when a previous turn included a commit request; each commit needs its own ask. Same goes for `git push` and any other action that publishes work outside the local repo.
12. **Short on columns, full on modules.** Model and column comments are one or two lines — trim the long ones in every file you touch. Module, class and method docstrings stay full: they explain usage and design (`engine/src/invana/core/telemetry/middleware.py` is the model). Code documentation stands alone — never cite a decision id (`TE3`, `(SR7)`) in code or tests. No history ([module-structure.md](docs/for-developers/module-structure.md) §5b).
13. **The backend owns every number.** Every metric Studio shows — durations, totals, counts, rates, tokens — is computed by the engine **once, when the fact settles**, stored in a column, and served by the API. Studio formats it; it never derives it (no `finished_at − started_at`, no summing step rows, no counting a list to show a total). Performance views and evals read the same stored column, so every surface shows one number. A windowed aggregate (p95 over 7 days, tokens today), a change against a prior period, a rate or a share is computed by the engine from stored columns and returned by its endpoint; a count of a list that may be paged is the API's `total`. Not covered: a count of a small list that is fully on screen (`Bound (3)`, a tab count, a selection), what the canvas draws right now, a live clock on something still running, "3m ago", and a meter's fill. The inventory and its phases are [metrics-are-stored](docs/for-developers/modules/platform/features/metrics-are-stored.md).
14. **`docs/` never names `.claude/`.** Nothing under `docs/` links to or cites a path in `.claude/` — no agent, skill, hook or team file. `docs/` describes the product; how the team builds it stays in `.claude/`.

## Hand-off at 300k tokens

Every session — the main one, one started with `--agent`, or a sub-agent — has a context budget of **300k tokens**
unless it is given another. The `context_budget` hook (`.claude/hooks/`, registered in `.claude/settings.json`) measures
every session and sub-agent after each tool call and warns past the budget; it never blocks. Past it (or once the
conversation is compacted — auto-compact fires at 30% of the window), hand off with the
**`/handoff` skill** (`.claude/skills/handoff/`): it stops cleanly, writes `.handoffs/<agent>-<task>-<n>.md` from its
template and starts the next session. Ravi can type `/handoff` at any time.

| Project rule | Detail |
|---|---|
| Another budget | A `Budget: 400k` line in a session's or sub-agent's brief, or a phase's `Budget` row in a project. Only the product manager sets one above 300k, with a reason, after trying to split the work — Ravi approves it with the project or the delegation |
| Observing | Every warning is logged to `.claude/team/.live/budget.jsonl` (gitignored) |
| Under a runner | Started by `/run-project` (or `scripts/migration/run.py`): set the row `partial` and stop — the runner starts the next session |
| Sub-agents | Return the hand-off to whoever delegated, which relaunches it |
| Limit | After 8 hand-offs on one task, stop and ask Ravi |
