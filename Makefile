.PHONY: help setup dev docs docs-build \
       engine-test engine-lint engine-format engine-migrate engine-migration \
       studio-test studio-lint studio-format studio-check-types \
       test lint format build clean

# ─── Default ────────────────────────────────────────────────────
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

# ─── Setup ──────────────────────────────────────────────────────
setup: ## Install all dependencies (dev tools + engine + studio + docs)
	uv sync
	uv run pre-commit install --install-hooks --hook-type pre-commit --hook-type commit-msg --hook-type pre-push
	cd engine && uv sync
	cd studio && pnpm install
	cd docs && uv sync
	@echo "\n✓ Setup complete"

# ─── Development ────────────────────────────────────────────────
dev: ## Start the engine (:8200) and studio (:8300) dev servers
	@(cd engine && uv run invana serve --reload) & \
	 (cd studio && pnpm --filter web dev --host 127.0.0.1) & \
	 wait

docs: ## Serve docs locally (http://localhost:8000)
	NO_MKDOCS_2_WARNING=1 uv run --directory docs mkdocs serve

docs-build: ## Build the docs site, failing on any warning
	NO_MKDOCS_2_WARNING=1 uv run --directory docs mkdocs build --strict

# ─── Engine ─────────────────────────────────────────────────────
engine-test: ## Run engine tests with coverage
	cd engine && uv run pytest -q

engine-lint: ## Lint engine (ruff check + format check)
	cd engine && uv run ruff check . && uv run ruff format --check .

engine-format: ## Format engine
	cd engine && uv run ruff check --fix . && uv run ruff format .

engine-migrate: ## Bring the app database to the newest revision
	cd engine && uv run invana migrate

engine-migration: ## Create a revision (usage: make engine-migration msg="add users")
	cd engine && uv run alembic revision --autogenerate -m "$(msg)"

# ─── Studio ─────────────────────────────────────────────────────
studio-test: ## Run studio tests with coverage
	cd studio && pnpm test --coverage

studio-lint: ## Lint studio (biome)
	cd studio && pnpm lint

studio-format: ## Format studio (biome)
	cd studio && pnpm biome check --write .

studio-check-types: ## Type-check every studio package
	cd studio && pnpm check-types

# ─── All ────────────────────────────────────────────────────────
test: engine-test studio-test ## Run all tests

lint: engine-lint studio-lint studio-check-types ## Lint everything

format: engine-format studio-format ## Format everything

build: ## Build studio + engine wheel
	cd studio && pnpm install --frozen-lockfile && pnpm build
	cd engine && uv build

# ─── Cleanup ────────────────────────────────────────────────────
clean: ## Remove build artifacts and caches
	rm -rf engine/dist/ engine/build/
	rm -rf studio/apps/*/dist/ studio/packages/*/dist/ studio/coverage/
	rm -rf docs/site/
	find engine -type d \( -name __pycache__ -o -name .pytest_cache \) -exec rm -rf {} + 2>/dev/null || true
