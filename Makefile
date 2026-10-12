# One set of commands for humans, AI assistants and CI.
.DEFAULT_GOAL := help
.PHONY: help setup up down models api worker mcp coach web web-setup web-check logs fmt lint typecheck test eval check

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
	docker compose exec ollama ollama pull llama-guard3:8b
	docker compose cp models/careercrew-guard.Modelfile ollama:/tmp/careercrew-guard.Modelfile
	docker compose exec ollama ollama create careercrew-guard -f /tmp/careercrew-guard.Modelfile

# Where the services send traces: the Aspire Dashboard from `make up`. The sidecars' address is
# in $(DAPR_CONFIG); change both together or the trace is split across two places.
api worker mcp coach: export OTEL_EXPORTER_OTLP_ENDPOINT ?= http://localhost:4317
# qwen3 "thinks" for minutes on a CPU before it answers; the Reader's task does not need it.
# Unset it (`MODEL_REASONING_EFFORT=`) for a model that rejects the setting.
worker coach eval: export MODEL_REASONING_EFFORT ?= none
DAPR_CONFIG ?= components/local/config.yaml

API_PORT ?= 8000
DAPR_HTTP_PORT ?= 3500

api: ## Start the API with its Dapr sidecar (http://localhost:8000; needs `make up`)
	dapr run --app-id api --app-port $(API_PORT) --dapr-http-port $(DAPR_HTTP_PORT) \
		--resources-path components/local --config $(DAPR_CONFIG) -- \
		uv run uvicorn careercrew_api.main:create_app --factory --port $(API_PORT)

WORKER_PORT ?= 8001
WORKER_DAPR_HTTP_PORT ?= 3501

worker: ## Start the Worker with its Dapr sidecar (needs `make up` and `make models`)
	dapr run --app-id worker --app-port $(WORKER_PORT) --dapr-http-port $(WORKER_DAPR_HTTP_PORT) \
		--resources-path components/local --config $(DAPR_CONFIG) -- \
		uv run uvicorn careercrew_worker.main:create_app --factory --port $(WORKER_PORT)

MCP_PORT ?= 8002
MCP_DAPR_HTTP_PORT ?= 3502

mcp: ## Start the MCP server with its Dapr sidecar (http://localhost:8002/mcp; needs `make up`)
	dapr run --app-id mcp --app-port $(MCP_PORT) --dapr-http-port $(MCP_DAPR_HTTP_PORT) \
		--resources-path components/local --config $(DAPR_CONFIG) -- \
		uv run uvicorn careercrew_mcp.main:create_app --factory --port $(MCP_PORT)

COACH_PORT ?= 8003

coach: ## Start the Interview Coach (http://localhost:8003; needs `make up` and `make models`)
	uv run uvicorn careercrew_coach.main:create_app --factory --port $(COACH_PORT)

web-setup: ## Install the web app's dependencies (needs Node.js 22)
	cd apps/web && npm ci

web: ## Start Mission Control (http://localhost:5173; needs `make api` and `make web-setup`)
	cd apps/web && npm run dev

web-check: ## Type-check, test and build the web app (CI runs this as its own job)
	cd apps/web && npm run check && npm run build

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

eval: ## Run the evals against the live local stack (slow; needs `make mcp`; not part of `check`)
	uv run pytest evals

check: lint typecheck test ## Everything CI runs; must pass before a task is done
