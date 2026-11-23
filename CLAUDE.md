# Invana

An ontology-governed decision intelligence platform for humans and AI agents. The person who decides is Ravi.

## Talk is not a request to write

**Strict, for every session and every agent.** Most of the time Ravi is only talking — with you or with an agent.

| Rule | Detail |
|---|---|
| Talk changes no file | A question, an idea or a discussion writes nothing — no doc, memory or code. Write only when Ravi asks for a write in that turn ("write it", "update X", "go ahead") |
| Stay in scope | A task changes only what it was asked for. No drive-by refactors, renames, doc tidies or fixes to unrelated problems |
| Found something? Say it | Anything that should change and was not asked for — a bug, a gap, a missing test, a security fix, a doc — is a line in the reply, never a change |

## Architecture

- **Monorepo**: `engine/` (Python 3.14, package `invana`: `api` · `backend` · `cli`) + `studio/` (React 19 + TypeScript) + `connectors/graphdb/` (one pip package per graph DB) + `docs/` — folder by folder in `docs/docs/architecture/code-map.md`, build order in `docs/docs/building/blocks.md`
- **Previous code**: `_engine/` · `_studio/` · `_docs/` hold the previous implementation. New code is written fresh — no copied code, path dependencies, symlinks or references to it
- **Distribution**: `pip install invana` (core) + `pip install invana-neo4j` (per connector) + Docker images
- **CLI**: `invana start`, `invana migrate`, `invana version`

## Stack

| Part | Stack |
|---|---|
| Engine | Python 3.14 · FastAPI + uvicorn (async) · uv · Ruff · pytest + pytest-asyncio + pytest-cov · SQLAlchemy async on PostgreSQL only · structlog + OpenTelemetry · JWT + OAuth2/SSO |
| Studio | React 19 + Vite · pnpm · TailwindCSS 4 · `@invana/design-kit` (shadcn) · `@invana/canvas` (PixiJS 8, WebGPU + WebGL) · Zustand + TanStack Query · Biome · Vitest + Testing Library + Playwright · CodeMirror 6 |
| Connectors | `connectors/graphdb/{db}/` — an independent pip package each (`invana-{db}`, imported as `invana_{db}`) (neo4j, memgraph, arcadedb, janusgraph, tinkergraph), own `pyproject.toml`, `.venv` and tests, depending on `invana` |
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
| Design content | Once Ravi asks for a write, it belongs in the document, not the reply — write it to the doc it governs and point at it. Until then, the reply carries it. |
| Data shapes | Whenever describing entities, columns, endpoints, enums, or config — table it, so the structure is visible at a glance. |
| Diagrams | User flows and journeys get **mermaid** diagrams in the doc, not prose walkthroughs. |

## Design rules

Every screen and board is composed from `@invana/design-kit` and `@invana/canvas`, tokens only. A component the kit
lacks is built in design-kit first, with a story — never in `studio/`; only a Studio-only composition of `@invana/*` and
tokens may live in `@invana-studio/ui`. Graph rendering is `@invana/canvas` alone — no PixiJS code in Studio.

## Rules

0. **Decisions live in documents.** A decision is written — once Ravi asks — into the doc it governs (present
   tense, no history). There is no RFC tree.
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
15. **Say it once, simply (DRY · KISS).** Every rule, fact and procedure has one home — the file that owns it.
    Everywhere else links to that
    home and never restates it; two copies drift into two answers. Prefer the simplest thing that works — fewer files,
    rules and words; no layer, option or abstraction without a present need.
