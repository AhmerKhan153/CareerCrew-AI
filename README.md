# CareerCrew

A hands-on lab for **Azure, open-source tooling, AI agents (MCP, A2A, AG-UI, multi-agent workflows) and DevOps**,
built as one small app: it tailors a resume to a job posting with AI agents you can watch working.
Cloud-agnostic by design: the same containers run free on a laptop and on Azure.

> Status: **Phase 1 — Local foundation.** See [docs/context/project-state.md](docs/context/project-state.md).

## Start here

| If you want to... | Read |
| --- | --- |
| Understand the project | [docs/blueprint/00-overview.md](docs/blueprint/00-overview.md) |
| See the architecture and workflow | [docs/blueprint/01-how-it-works.md](docs/blueprint/01-how-it-works.md) |
| See what's next | [docs/backlog.md](docs/backlog.md) (in Claude Code: `/next`) |
| Know the rules (humans and AI) | [AGENTS.md](AGENTS.md) |
| Work with an AI assistant | [docs/ai-workflow.md](docs/ai-workflow.md) |
| Know why something is the way it is | [docs/adr/](docs/adr/) |
| Fix something that broke | [docs/runbooks/troubleshooting.md](docs/runbooks/troubleshooting.md) |

## Quick start (WSL + VS Code)

Everything runs directly in WSL (Ubuntu) with Docker Desktop; see ADR-0006.

```bash
# One-time tools
sudo apt update && sudo apt install -y make
curl -LsSf https://astral.sh/uv/install.sh | sh
wget -q https://raw.githubusercontent.com/dapr/cli/master/install/install.sh -O - | /bin/bash

# Project
cd /mnt/c/Users/ahmer/careercrew
git init -b main
make setup      # dependencies, git hooks, .env and local secrets file
make check      # lint, types, tests
make up         # local stack: DocumentDB, RabbitMQ, Azurite, Aspire Dashboard, Ollama (+ Dapr)
make models     # pull local models
```

Traces: http://localhost:18888 · RabbitMQ: http://localhost:15672

### Run the API

```bash
make api        # API on http://localhost:8000 with a Dapr sidecar (needs `make up` first)

curl -X POST http://localhost:8000/runs -H 'content-type: application/json' \
  -d '{"resume_file": "resumes/me.pdf", "job_posting": "Cloud AI Engineer with Azure and Python experience."}'
# 202 {"schema_version":"1","run_id":"...","status":"queued"}
```

`POST /runs` validates the body as a `RunRequest` and publishes it to the `runs` topic on the Dapr `jobs`
component (RabbitMQ locally). Invalid input returns 422. `GET /health` returns `{"status":"ok"}`.
Limits on untrusted input: request body up to 5 MB (413 above that); `resume_file` is a relative path of up to
255 characters with no `..`; the run ID is always created by the server.
Until the Worker subscribes (story P1-04) RabbitMQ has no queue for the topic, so a queued run is not kept.

## Layout

```
AGENTS.md / CLAUDE.md   rules and context for AI assistants
.claude/                Claude Code commands, reviewer subagent, permissions, hooks
docs/blueprint/         the locked plan          docs/adr/      decisions
docs/context/           current state, glossary  docs/runbooks/ troubleshooting
packages/contracts/     typed messages shared by every service
packages/ports/         interfaces the apps depend on; adapters implement them
apps/                   api, worker, coach, mcp, web  (built in Phases 1-2)
components/             Dapr components: local/ and azure/
infra/                  Bicep modules (Phase 3)
evals/                  AI quality tests (Phase 2+)
```
