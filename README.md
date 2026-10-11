# CareerCrew

[![ci](https://github.com/AhmerKhan153/CareerCrew-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/AhmerKhan153/CareerCrew-AI/actions/workflows/ci.yml)

A hands-on lab for **Azure, open-source tooling, AI agents (MCP, A2A, AG-UI, multi-agent workflows) and DevOps**,
built as one small app: it tailors a resume to a job posting with AI agents you can watch working.
Cloud-agnostic by design: the same containers run free on a laptop and on Azure.

> Status: **Phase 2 — Agents, locally.** See [docs/context/project-state.md](docs/context/project-state.md).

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
  -d '{"resume_file": "resumes/sample_resume.docx", "job_posting": "Cloud AI Engineer with Azure and Python experience."}'
# 202 {"schema_version":"1","run_id":"...","status":"queued"}
```

`POST /runs` validates the body as a `RunRequest` and publishes it to the `runs` topic on the Dapr `jobs`
component (RabbitMQ locally). Invalid input returns 422. `GET /health` returns `{"status":"ok"}`.
Limits on untrusted input: request body up to 5 MB (413 above that); `resume_file` is a relative path of up to
255 characters with no `..`; the run ID is always created by the server.
`resume_file` names a DOCX file that is already in the `files` store (Azurite locally). There is no upload
endpoint yet: put the sample there once, through the Worker's sidecar (needs `make worker` running):

```bash
printf '{"operation":"create","metadata":{"blobName":"resumes/sample_resume.docx"},"data":"%s"}' \
  "$(base64 -w0 apps/worker/tests/fixtures/sample_resume.docx)" |
  curl -X POST http://localhost:3501/v1.0/bindings/files -H 'content-type: application/json' --data-binary @-
```

### Run the Worker

```bash
make worker     # Worker on http://localhost:8001 with its own Dapr sidecar (needs `make up` and `make models`)

curl http://localhost:8000/runs/<run_id>
# 200 {"schema_version":"1","run_id":"...","status":"succeeded","result":"Cloud AI Engineer ...","error":null}
```

The Worker's sidecar subscribes to the `runs` topic and delivers each run to the Worker over HTTP. The Worker
runs it as an Agent Framework workflow: Reader → Profile → Match → Tailor ⇄ Critic → Approve. For now the
Reader and Profile do real work; the other steps are stubs that later stories fill in. The Reader first asks a safety
model (Llama Guard) whether the posting carries hidden instructions, then a model with **no tools** lists the
role title and requirements as `JobRequirements`. That list, as JSON, is the run's `result` for now. A flagged
posting is still read (the Worker logs a warning); see ADR-0008 for why. The Worker saves `queued` → `running` → `succeeded` or `failed` in the Dapr `statestore`
(Redis locally). `GET /runs/{run_id}` on the API reads that state; an unknown run returns 404.

The Profile step makes the resume searchable (ADR-0009). It reads the DOCX from the Dapr `files` binding,
turns it into Markdown with Docling, and splits that into lines: one per paragraph, list item or table row,
each with the headings it stood under. An embedding model turns every line into a vector, and lines and
vectors go to DocumentDB through `pymongo` (collections `profiles` and `resume_lines`, with a vector index).
The resume's ID is the SHA-256 of the file, so the same file is read and embedded once; only that ID travels
on to the next step. No model reads the resume here. A resume that cannot be found or read fails the run.

After every step the workflow saves a checkpoint in the same `statestore` (ADR-0007). Stop the Worker in the
middle of a run and start it again: the run is delivered again and continues after the last finished step
(the Worker logs `resuming from the checkpoint after <step>`).

- The models are chosen by `MODEL_BASE_URL`, `MODEL_READER`, `MODEL_SAFETY` and `MODEL_EMBEDDING`; any
  OpenAI-compatible server works. `make models` pulls them and builds `careercrew-guard` from `models/careercrew-guard.Modelfile`
  (about 5 GB more; 8 GB of memory is the minimum, and Ollama keeps one model loaded at a time).
- A run takes about a minute on a CPU. `make worker` sets `MODEL_REASONING_EFFORT=none` so `qwen3:4b` answers
  without minutes of "thinking"; `MODEL_TIMEOUT_SECONDS` (300) limits one call.
- Start the Worker once before posting the first run: RabbitMQ creates the queue when the Worker first
  subscribes, and drops anything published before that. Afterwards the queue keeps runs while the Worker is down.
- Runs are processed one at a time (`prefetchCount` in `components/local/jobs.yaml`). If the Worker cannot save
  a run's state it answers `RETRY` and Dapr delivers the run again (`components/local/resiliency.yaml`).
- The Worker reads the database address from the Dapr `secrets` store (the secret `documentdb-uri`, in
  `secrets/local.json` locally) when the first run needs it. Only DOCX resumes can be read for now.
- `make eval` runs the Reader, safety and Profile evals against the live models and the local DocumentDB
  (minutes; not part of `make check`). The Profile eval needs `DOCUMENTDB_URI` exported; see `.env.example`.

### See a run's trace

Open the Aspire Dashboard at http://localhost:18888 → **Traces**. Each run is one trace that starts at
`careercrew-api: POST /runs` and goes through both Dapr sidecars to the Worker and its model call
(`chat qwen3:4b`, with token counts). To find one run, add the filter `run_id` = the ID that `POST /runs` returned.

- `packages/telemetry` sets up OpenTelemetry for both services. They trace when `OTEL_EXPORTER_OTLP_ENDPOINT`
  is set; `make api` and `make worker` set it to `http://localhost:4317` unless your shell already has a value.
- The sidecars send their own spans to the same place (`components/local/config.yaml`).
- Spans hold IDs, names, timings and token counts. Everything else is removed before export
  (`careercrew_telemetry/scrub.py`): URL paths and query strings, exception messages and stack traces, and
  anything that is not a well-formed run ID. The posting and the result are never recorded.

## Layout

```
AGENTS.md / CLAUDE.md   rules and context for AI assistants
.claude/                Claude Code commands, reviewer subagent, permissions, hooks
docs/blueprint/         the locked plan          docs/adr/      decisions
docs/context/           current state, glossary  docs/runbooks/ troubleshooting
packages/contracts/     typed messages shared by every service
packages/ports/         interfaces the apps depend on; adapters implement them
packages/dapr/          Dapr adapters shared by the services (sidecar HTTP API)
packages/documentdb/    MongoDB API adapter: resume lines and vector search (`pymongo`)
packages/agents/        the tailoring workflow and its steps; prompts as versioned files
apps/                   api, worker, coach, mcp, web  (built in Phases 1-2)
components/             Dapr components: local/ and azure/
models/                 Ollama model files (the safety model's policy)
infra/                  Bicep modules (Phase 3)
evals/                  AI quality tests against the live model (`make eval`)
```
