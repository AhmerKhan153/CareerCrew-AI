# One set of commands for humans, AI assistants and CI.
.DEFAULT_GOAL := help
.PHONY: help setup up down models api logs fmt lint typecheck test check

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-10s %s\n", $$1, $$2}'

setup: ## Install dependencies, git hooks and local config (safe to re-run)
	uv sync
	uv run pre-commit install
	@[ -f .env ] || cp .env.example .env
	@[ -f secrets/local.json ] || cp secrets/local.example.json secrets/local.json

up: ## Start the local stack (Compose + Dapr)
	@dapr --version >/dev/null 2>&1 && (docker ps --format '{{.Names}}' | grep -q dapr_redis || dapr init) || echo "Install the Dapr CLI first"
	docker compose up -d

down: ## Stop the local stack
	docker compose down

models: ## Pull the local models used by the agents
	docker compose exec ollama ollama pull qwen3:4b
	docker compose exec ollama ollama pull phi4-mini
	docker compose exec ollama ollama pull nomic-embed-text

API_PORT ?= 8000
DAPR_HTTP_PORT ?= 3500

api: ## Start the API with its Dapr sidecar (http://localhost:8000; needs `make up`)
	dapr run --app-id api --app-port $(API_PORT) --dapr-http-port $(DAPR_HTTP_PORT) \
		--resources-path components/local -- \
		uv run uvicorn careercrew_api.main:create_app --factory --port $(API_PORT)

logs: ## Tail logs from the local stack
	docker compose logs -f --tail 100

fmt: ## Format code
	uv run ruff format .
	uv run ruff check --fix .

lint: ## Lint
	uv run ruff check .
	uv run ruff format --check .

typecheck: ## Type-check
	uv run mypy

test: ## Run tests
	uv run pytest

check: lint typecheck test ## Everything CI runs; must pass before a task is done
