# Contributing to Invana

Thanks for helping build Invana. This guide covers three things:

1. [Local setup](#local-setup): get the engine, Studio and a graph database running on your machine.
2. [Contributing a feature](#contributing-a-feature): how a feature goes from idea to code.
3. [Raising a pull request](#raising-a-pull-request): branches, commits, changesets, checks and review.

## Local setup

### Prerequisites

| Tool | Version | Used for |
|---|---|---|
| Python | 3.14+ | the engine and the connector packages |
| Node.js | 22+ | Studio |
| [uv](https://docs.astral.sh/uv/) | latest | Python packages |
| [pnpm](https://pnpm.io/) | latest | Node packages |
| Docker and Docker Compose | latest | Postgres, the graph databases and S3 storage |

### Quick start

```bash
# 1. Clone, then install every dependency and the pre-commit hooks
git clone https://github.com/invana/invana.git
cd invana
make setup

# 2. Start Postgres, Neo4j and S3 storage
docker compose up -d

# 3. Bring the app database to the newest revision
make engine-migrate

# 4. Start the engine (:8200) and Studio (:8300) with hot reload
make dev

# 5. Create your first platform admin (the password is prompted for twice)
uv run --directory engine invana users create --username admin --email admin@example.com --admin
```

Open Studio at <http://localhost:8300> and sign in. The engine API is at <http://localhost:8200>, with OpenAPI at
<http://localhost:8200/api/docs>.

`make help` lists every command.

### Loading the sample data

Follow the [airways demo](demos/airways/README.md). It builds a Graph the way a user does: the Graph
and its database, then models, records, stitches, and the guardrails and worlds that bound them.

### What is in the repo

| Path | What it is | Stack |
|---|---|---|
| `engine/` | The engine, package `invana`: `api` (REST), `cli` (the `invana` command) and `backend` (the SDK both are built on) | Python, FastAPI, SQLAlchemy, uv |
| `studio/` | Studio, a pnpm and Turborepo workspace | React 19, TypeScript, Vite, TailwindCSS 4 |
| `studio/apps/web/` | The Studio app, plus the Playwright e2e suite (`e2e/`) | |
| `studio/packages/` | Workspace packages, including the generated `api-client` and `auth` | |
| `connectors/` | One pip package per connector, by category: `graphdb/` (`invana-neo4j`, `invana-memgraph`, …), `sql/` (`invana-postgres`), `tools/` (`invana-tavily`) | Python |
| `demos/` | Step-by-step demos, starting with `airways` | |
| `datasets/` | Sample datasets: `movies`, `drug-interactions` | |
| `docker/` | Config for the Compose services | |

### Local infrastructure

`docker compose up -d` starts the core stack:

| Service | What it is for | Port(s) |
|---|---|---|
| postgres | App-state database | 5432 |
| neo4j | Default graph database | 7474, 7687 |
| storage | S3-compatible storage (RustFS), bucket `invana-storage` | 9000 |

The engine and Studio run on your host (`make dev`), not in Compose.

Other graph databases and the observability stack are opt-in through Compose profiles:

```bash
docker compose --profile memgraph up -d     # or janusgraph, arcadedb
docker compose --profile extra-dbs up -d    # every extra database
docker compose --profile telemetry up -d    # HyperDX: traces, logs, metrics on 8080; OTLP on 4317 and 4318
docker compose --profile test up -d         # the databases the engine and connector tests run against
```

Pass the same `--profile` to `down` or `stop`, or use `docker compose down --remove-orphans`.

### Running the engine or Studio alone

```bash
make dev                                          # both at once
cd engine && uv run invana serve --reload         # the engine alone
cd studio && pnpm --filter web dev                # Studio alone
```

### Users

Every screen except sign-in needs a user, and none is created for you. The `invana users` commands act on the
database directly, so they need no sign-in:

```bash
uv run --directory engine invana users create --username <username> --email <email> --admin
uv run --directory engine invana users set-password --username <username>
uv run --directory engine invana users set-admin --username <username> --on
uv run --directory engine invana users set-active --username <username> --off
```

- Leave out `--admin` for an ordinary account.
- The password is prompted for twice and never echoed; `--password` is accepted for scripts.
- A user the operator gave a password changes it at their next sign-in.
- `invana login` saves an API key so the other CLI commands run as you; `invana whoami` and `invana logout` go with it.

After pulling someone else's migration, run `make engine-migrate`.

### Environment variables

`.env.example` at the repo root is the template for every optional variable, for both the engine and Studio.

| Variable | Needed when | Notes |
|---|---|---|
| `INVANA_SECRET_KEY` | production | JWT signing key. Development falls back to an insecure default and warns at startup |
| `INVANA_ENCRYPTION_KEY` | production | Fernet key for connection secrets at rest |
| `INVANA_DATABASE_URL` | optional | The app-state database; the default matches Compose |
| `INVANA_TELEMETRY_*` | optional | Turn telemetry on and point it at an OTLP endpoint |
| `INVANA_ACCESS_TOKEN_MINUTES`, `INVANA_REFRESH_TOKEN_DAYS` | optional | Token lifetimes. Every setting is in `engine/src/invana/backend/core/config.py` |
| `VITE_API_BASE_URL` | optional | Studio's API base, default `http://localhost:8200` |

Generate the two production keys:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(48))'
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Where each file is read from:

| Part | Reads |
|---|---|
| Engine | `.env` in the directory it starts from: `engine/.env` with `make dev` |
| Studio | `studio/apps/web/.env.local` |

### Ports

| Service | Port | Override |
|---|---|---|
| Engine | 8200 | `INVANA_PORT` or `invana serve --port` |
| Studio | 8300 | `studio/apps/web/vite.config.ts` |
| Postgres | 5432 | `docker-compose.yml` |

### Engine dependencies

`uv sync` is exact: it removes anything you don't ask for. `make setup` runs `cd engine && uv sync`, which installs
the `dev` group: the test tools, every LLM SDK and every connector package. If an import that worked yesterday fails
today, re-run it first.

A plain `pip install invana` stays small; a driver comes with its connector package, or with an extra:

| Extra | Adds |
|---|---|
| `cypher` | the Bolt driver (Neo4j, Memgraph) |
| `gremlin` | the Gremlin driver (TinkerGraph, JanusGraph, ArcadeDB) |
| `mcp` | remote MCP servers |
| `anthropic` | the Anthropic API |
| `claude-agent` | Claude through the Claude Code CLI |

## Contributing a feature

The maintainers own the product's direction. **Every feature starts as an issue the maintainers accept**, and the
issue says what to build.

| Rule | What it means |
|---|---|
| Start from an issue | Propose an idea in an issue or discussion. Build only what an accepted issue describes |
| Stay in its scope | Anything the issue doesn't ask for is out of scope. Don't build or scaffold it |
| Ask, don't decide | A design question goes in the issue, and a maintainer answers it |

### Studio features

- **Start from the user's journey, not the components.** Name the actor and the goal. Map the steps, including the empty, loading, error and permission-denied states. Draw it as a mermaid flowchart in the issue. Only then name the routes, pages and components.
- **Compose from `@invana/design-kit`.** Don't build custom components in Studio. If the kit lacks something, add it to the kit with a story first. The only exception is a Studio-only composition of kit components, which goes in `@invana-studio/ui`.
- **Use tokens only.** No literal colours, and no hard-coded control heights.
- **Graph rendering goes through `@invana/canvas`.** No PixiJS code in Studio.
- **A kit change reaches Studio through a release.** Publish design-kit or canvas, then bump the version in Studio; a local link is never committed.

### Engine features

- Every new table or column comes with an Alembic migration: `make engine-migration msg="add foo table"`.
- A change to the API changes Studio's generated client. Regenerate it with `make api-client` and commit the diff; CI fails if it drifts.
- A connector is its own package under `connectors/<category>/<name>/`, registered under the `invana.connectors` entry point with a `manifest.yaml` beside its code.

### Tests

| Rule | Detail |
|---|---|
| Same standards as source | Tests are linted, formatted and type-checked like the code they test, e2e specs included |
| Few tests, but meaningful | A few positive and negative cases per behaviour, not many random ones |
| No mocks | Engine tests run against real graph databases and Postgres. Mock only when a reviewer asks for it |
| Coverage | 80% minimum for both the engine and Studio |
| Where | Engine: `engine/tests/<module>/`. Connectors: each package's `tests/`. Studio units: `*.test.tsx` next to the code. Studio e2e: `studio/apps/web/e2e/` |

> **Engine and connector tests clear the graph database they run against.** Start them with
> `docker compose --profile test up -d`, not against a database you mind losing.

## Raising a pull request

### 1. Branch from an up-to-date `main`

```bash
git switch main && git pull
git switch -c feat/loads-undo
```

| Prefix | For |
|---|---|
| `feat/` | a new feature |
| `fix/` | a bug fix |
| `docs/` | documentation only |
| `refactor/` | a code change with no change in behaviour |
| `chore/` | maintenance, dependencies, tooling |

Never commit to `main` directly. Work reaches `main` only through a pull request.

### 2. Commit with Conventional Commits

The `commit-msg` hook ([commitizen](https://commitizen-tools.github.io/commitizen/)) rejects any message that doesn't follow the format.

**Format:** `<type>(<optional scope>): <description>`

| Type | Use when |
|---|---|
| `feat` | adding a feature |
| `fix` | fixing a bug |
| `docs` | changing documentation only |
| `style` | formatting, with no logic change |
| `refactor` | changing code without fixing or adding anything |
| `perf` | improving performance |
| `test` | adding or updating tests |
| `build` | changing the build system or dependencies |
| `ci` | changing CI configuration |
| `chore` | maintenance |
| `revert` | reverting a commit |
| `bump` | bumping versions |

```
feat(loads): undo a load and flag what cites it
fix(connectors): handle Neo4j connection timeout
docs: describe the connectors in the README
```

Scopes are optional. Use the module or package name (`engine`, `studio`, `loads`, `connectors`).

#### What the hooks check

`make setup` installs three git hooks. A failing hook stops the commit or the push until you fix the errors.

| When | Checks | Scope |
|---|---|---|
| `git commit` (message) | Conventional Commits format | the message |
| `git commit` | `ruff check --fix` and `ruff format` over `engine/` and `connectors/`; Biome over `studio/` | the staged files |
| `git push` | `ruff check` and `ruff format --check` over the whole engine | when the push touches `engine/` |
| `git push` | `pnpm check-types` over every package and `pnpm lint` (Biome, where a warning fails too) | when the push touches `studio/` |
| Pull request to `main` (CI) | The lint checks above, the generated API client check, plus a changeset check | the whole repo |

- **Cloned before the push hook existed?** Run `make setup` once more to install it.
- **Don't bypass the hooks.** On every branch except a pull request to `main`, they are the only check. `--no-verify` skips them, and the errors come back when the PR runs CI.
- Run the push checks without pushing: `uv run pre-commit run --hook-stage pre-push --all-files`.

### 3. Add a changeset

Every user-facing change needs one:

```bash
pnpm changeset
```

This adds a file to `.changeset/` that describes the change and its semver impact. Invana releases as one version, so pick the bump for the whole product.

### 4. Run the checks before you open the PR

| Check | Command |
|---|---|
| Lint everything, Studio types included | `make lint` |
| All tests (engine, connectors, Studio units) | `make test` |
| Generated API client is current | `make api-client`, then `git diff studio/packages/api-client` shows nothing |
| Studio e2e | `make studio-e2e` (starts the engine and Studio unless they are running) |

### 5. Open the pull request

```bash
git push -u origin feat/loads-undo
```

Open the PR against `main` and fill in every section of the [template](.github/PULL_REQUEST_TEMPLATE.md):

| Section | What to write |
|---|---|
| Summary | What the PR does, in one or two lines |
| Type and Component | Tick what applies |
| Changes | The key changes, and the issue each one implements |
| Testing | What you tested and how. Say so if something was not run |
| Checklist | Conventional commits, tests, lint, changeset |
| Screenshots | Required for any Studio change |
| Related Issues | `Fixes #123` or `Relates to #456` |

### 6. Review and merge

- CI runs the lint checks, the generated API client check and the changeset check on the PR, and they must pass. Tests don't run on PRs; run them yourself (step 4). A maintainer can run the full suite from the Actions tab.
- At least one approving review is required.
- Reviewers check the code against the issue. Anything the issue doesn't ask for is taken out.
- PRs are squash-merged. The PR title becomes the commit message, so it must also follow Conventional Commits.

## Code of Conduct

Be respectful and constructive. We follow the [Contributor Covenant](https://www.contributor-covenant.org/).
