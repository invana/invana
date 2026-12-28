.PHONY: help setup dev e2e-up e2e-down \
       engine-test engine-lint engine-format engine-migrate engine-migration connectors-test \
       studio-test studio-lint studio-format studio-check-types api-client studio-e2e \
       test lint format build clean

# ─── Default ────────────────────────────────────────────────────
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

# ─── Setup ──────────────────────────────────────────────────────
setup: ## Install all dependencies (dev tools + engine + studio)
	uv sync
	uv run pre-commit install --install-hooks --hook-type pre-commit --hook-type commit-msg --hook-type pre-push
	cd engine && uv sync
	cd studio && pnpm install
	@echo "\n✓ Setup complete"

# ─── Development ────────────────────────────────────────────────
dev: ## Start the engine (:8200) and studio (:8300) dev servers
	@(cd engine && uv run invana serve --reload) & \
	 (cd studio && pnpm --filter web dev) & \
	 wait

# ─── Test databases ─────────────────────────────────────────────
E2E_COMPOSE = docker compose -f docker-compose.e2e.yml --profile memgraph --profile janusgraph

e2e-up: ## Start the throwaway databases the tests run against
	$(E2E_COMPOSE) up -d --wait

e2e-down: ## Stop them and drop their data
	$(E2E_COMPOSE) down -v

# ─── Engine ─────────────────────────────────────────────────────
engine-test: ## Run engine tests with coverage (needs: make e2e-up)
	cd engine && uv run pytest -q

connectors-test: ## Run each rewritten connector package's tests
	@for dir in connectors/*/*/; do \
		(echo "  $$dir" && cd $$dir && uv run pytest -q) || exit 1; \
	done

connectors-coverage: ## Run connector tests with coverage, all or connector=<folder> (needs: make e2e-up)
	@for dir in $(or $(connector),connectors/*/*/); do \
		pkg=$$(basename $$dir); \
		(echo "  $$dir" && cd $$dir && uv run --frozen --with pytest-cov pytest -q --cov=invana_$$pkg --cov-branch \
			--cov-report=xml:coverage/coverage.xml --cov-report=term) || exit 1; \
	done

engine-lint: ## Lint engine and the connector packages (ruff check + format check)
	cd engine && uv run ruff check . ../connectors && uv run ruff format --check . ../connectors

engine-format: ## Format engine
	cd engine && uv run ruff check --fix . && uv run ruff format .

engine-migrate: ## Bring the app database to the newest revision
	cd engine && uv run invana migrate

engine-migration: ## Create a revision (usage: make engine-migration msg="add users")
	cd engine && uv run alembic revision --autogenerate -m "$(msg)"

# ─── Studio ─────────────────────────────────────────────────────
studio-test: ## Run studio tests with coverage
	cd studio && pnpm test --coverage

# ─── Coverage ───────────────────────────────────────────────────
coverage: engine-test connectors-coverage studio-test coverage-report ## Run every suite, then build coverage/index.md (needs: make e2e-up)

coverage-report: ## Build coverage/index.md from the last runs (runs no tests)
	python3 scripts/coverage_report.py

studio-lint: ## Lint studio (biome)
	cd studio && pnpm lint

studio-format: ## Format studio (biome)
	cd studio && pnpm biome check --write .

studio-check-types: ## Type-check every studio package
	cd studio && pnpm check-types

studio-e2e: ## Run the Playwright specs (starts the engine and Studio unless running)
	cd studio && pnpm --filter web test:e2e

api-client: ## Regenerate the Studio API client from the engine's OpenAPI (no server needed)
	cd engine && uv run python -c "import json; from invana.api.app import create_app; print(json.dumps(create_app().openapi(), indent=2))" > ../studio/packages/api-client/openapi.json
	cd studio && pnpm --filter @invana-studio/api-client generate && pnpm biome format --write packages/api-client/openapi.json packages/api-client/src/schema.d.ts > /dev/null

# ─── All ────────────────────────────────────────────────────────
test: engine-test connectors-test studio-test ## Run all tests

lint: engine-lint studio-lint studio-check-types ## Lint everything

format: engine-format studio-format ## Format everything

build: ## Build studio + engine wheel
	cd studio && pnpm install --frozen-lockfile && pnpm build
	cd engine && uv build

# ─── Cleanup ────────────────────────────────────────────────────
clean: ## Remove build artifacts and caches
	rm -rf engine/dist/ engine/build/
	rm -rf studio/apps/*/dist/ studio/packages/*/dist/ studio/coverage/
	find engine -type d \( -name __pycache__ -o -name .pytest_cache \) -exec rm -rf {} + 2>/dev/null || true
