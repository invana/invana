# Invana

An ontology-governed decision intelligence platform for humans and AI agents ([vision](specs/vision.md)). Every agent follows
the vision's [philosophy](specs/vision.md#how-invana-names-itself); the person who decides is Ravi.

## Talk is not a request to write

**Strict, for every session and every agent.** Most of the time Ravi is only talking — with you or with an agent.

| Rule | Detail |
|---|---|
| Talk changes no file | A question, an idea or a discussion writes nothing — no doc, spec, feature file, memory or code. Write only when Ravi asks for a write in that turn ("write it", "update X", "go ahead") |
| Stay in scope | A task changes only what it was asked for. No drive-by refactors, renames, doc tidies or fixes to unrelated problems |
| Found something? Say it | Anything that should change and was not asked for — a bug, a gap, a missing test, a security fix, a doc — is a line in the reply, never a change |

## Specs

Every new requirement starts as a spec in `specs/`. Each user story is a folder — `story.md`, the source of truth,
and `task.md`, its tasks. The format and templates are [`scripts/specs/format.md`](scripts/specs/format.md) and
`scripts/specs/templates/`; `python3 scripts/specs/check.py` enforces them. The product's words are
`docs/for-developers/terminology.md` — code, UI copy and docs follow it.

## Architecture

- **Monorepo**: `engine/` (Python 3.14 + FastAPI) + `studio/` (React 19 + TypeScript) + `integrations/` (connector packages)
- **Distribution**: `pip install invana` (core) + `pip install invana-neo4j` (per connector) + Docker images
- **CLI**: `invana start`, `invana migrate`, `invana version`

## Stack

| Part | Stack |
|---|---|
| Engine | Python 3.14 · FastAPI + uvicorn (async) · uv · Ruff · pytest + pytest-asyncio + pytest-cov · SQLAlchemy async (SQLite dev, PostgreSQL prod) · JWT + OAuth2/SSO |
| Studio | React 19 + Vite · pnpm · TailwindCSS 4 · `@invana/design-kit` (shadcn) · `@invana/canvas` (PixiJS 8, WebGPU + WebGL) · Zustand + TanStack Query · Biome · Vitest + Testing Library + Playwright · CodeMirror 6 |
| Integrations | `integrations/invana-{db}/` — an independent pip package each (neo4j, memgraph, arcadedb, janusgraph, neptune, tinkergraph), own `pyproject.toml`, `.venv` and tests, depending on `invana` |
| Infrastructure | GitHub Actions · pre-commit (ruff, biome, commitizen) · unified SemVer + CalVer tags · changesets · multi-target Dockerfile (engine, studio) on Docker Hub (`invana/engine`, `invana/studio`) · MkDocs Material |

## Supported graph databases

Cypher: Neo4j, Memgraph, ArcadeDB · Gremlin: JanusGraph, Amazon Neptune, TinkerGraph, ArcadeDB · Vector: a mixin for
databases with a vector index. What Invana does for its users is `README.md` › *Core features*.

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

## Design rules

Every screen and board is composed from `@invana/design-kit` and `@invana/canvas`, tokens only. A component the kit
lacks is built in design-kit first, with a story — never in `studio/`; only a Studio-only composition of `@invana/*` and
tokens may live in `@invana-studio/ui`. Graph rendering is `@invana/canvas` alone — no PixiJS code in Studio.

## Rules

0. **Decisions live in documents.** A decision is written — once Ravi asks — into the feature
   file or module spec it governs (its Decisions table, present tense, no history); a new feature gets its index row
   and its own file. There is no RFC tree.
1. **No code without complete implementation design decisions**, written down first (rule 0).
2. **When in doubt, ask — with a recommendation:** the options, your pick and why.
3. make the development setup work across operating systems for seamless community developer contributions. 
4. Engine and Studio are built together, distributed flexibly (one image or separate).
5. Don't write too many tests, write few positive and negative tests, not soo many random tests.
6. Coverage target: 80% minimum for both engine and studio.
7. Don't mock the tests, unless asked, always test using graph databases.
8. Every user-facing change requires a changeset.
9. Studio UI components — **Design rules** above.
10. Graph rendering — **Design rules** above.
11. **Never commit, push or publish automatically.** Only when the current turn asks for it; an earlier ask never
    carries over, and finishing a task is not an ask.
12. **Short on columns, full on modules** — one-line column comments, full docstrings, no decision ids in code.
13. **The backend owns every number** — the engine stores every metric when the fact settles; Studio formats, never derives.
14. **`docs/` never names `.claude/`.** `docs/` describes the product, not how it is built with agents.
15. **Say it once, simply (DRY · KISS).** Every rule, fact and procedure has one home — the file that owns it —
    `specs/` the product, this file the working rules. Everywhere else links to that
    home and never restates it; two copies drift into two answers. Prefer the simplest thing that works — fewer files,
    rules and words; no layer, option or abstraction without a present need.
