# Project state

> Living file. Update it at the end of every task (`/update-state`). AI assistants read it first.

**Last updated:** 2026-10-06
**Current phase:** Phase 2 — Agents, locally (started early, 5 Oct)
**Next milestone:** the Reader agent extracts requirements safely from an untrusted posting (P2-02).

## Done

- Blueprint locked and committed to `docs/blueprint/` (online source: CareerCrew — Project Blueprint).
- Repo scaffold: AI rules (`AGENTS.md`, `CLAUDE.md`), Claude Code settings, Compose stack,
  Dapr components (local + Azure templates), contracts package, CI and Dependabot (`.github/` holds only those two), ADRs 0001–0006.

- **P1-01 Project tooling works** (3 Oct): `make setup` and `make check` pass (6 tests); first commit on `main`.
- **P1-02 Local stack runs** (3 Oct): documentdb, rabbitmq, azurite, aspire, ollama and Dapr's Redis up; models
  `qwen3:4b`, `phi4-mini`, `nomic-embed-text` pulled; Azurite key in `secrets/local.json` (confirmed by the developer).

- **P1-03 API service accepts a run** (4 Oct): `apps/api` (FastAPI) with `GET /health` and `POST /runs`; the run is
  published to topic `runs` on Dapr `jobs` and a server-minted run ID is returned with 202. New `packages/ports`
  (`JobPublisher`); new contract `RunAccepted`. Dapr is called over its HTTP API with `httpx` (no Dapr SDK).
  Start with `make api`. Untrusted input is limited at the API (`RunSubmission`: 5 MB body, safe `resume_file`,
  no caller run ID); the `RunRequest` contract is unchanged. 36 tests.

- **P1-04 Worker processes a run** (4 Oct): `apps/worker` (FastAPI) is subscribed to `runs` on Dapr `jobs`, makes
  one model call through the `ChatModel` port (`openai` SDK adapter; Ollama locally) and saves `RunState` through
  the `RunStateStore` port (new `packages/dapr`, keys `run:<id>`). API: `GET /runs/{run_id}`; `POST /runs` saves
  `queued` first. Prompts are files in new `packages/agents`; `make eval` runs them against the live model.
  Start with `make worker`. Verified end to end through both sidecars. 125 tests, 3 evals.

- **P1-05 One trace across the system** (4 Oct): new `packages/telemetry` (the only package that imports the
  OpenTelemetry SDK). Each service gets its own tracer provider: FastAPI's built-in tracing for requests, httpx
  instrumentation for calls to Dapr, `run_scope` to put `run_id` on every span, and a GenAI `chat <model>` span
  around the model call (model, provider, token counts; never text). Spans are scrubbed before export
  (allow-listed attributes only; no URL paths, query strings, exception messages or malformed run IDs).
  Sidecars export to Aspire through `components/local/config.yaml`. Verified live: one trace of 14 spans,
  API → sidecar → RabbitMQ → sidecar → Worker → model. 162 tests.

- **P1-06 Repo on GitHub with CI** (4 Oct): `main` is on `https://github.com/AhmerKhan153/CareerCrew-AI` (private).
  CI (`lint, types, tests` and `secret scan`) is green, as confirmed by the developer. Python is pinned to 3.12 in
  `.python-version`; CI installs with `uv sync --locked`. Dependabot opened its first three pull requests
  (`actions/checkout`, `astral-sh/setup-uv`, `gitleaks/gitleaks-action`). Branch protection is deferred.
- **P2-01 Agent Framework workflow with checkpoints** (6 Oct): the Worker runs each run as an Agent Framework
  workflow, Reader → Profile → Match → Tailor ⇄ Critic → Approve (`packages/agents`; only the Reader does real
  work, the rest are stubs). Checkpoints go to the Dapr `statestore` as JSON through `DaprCheckpointStorage`
  (`careercrew_dapr.checkpoints`, ADR-0007); a run that is delivered again resumes from the last one. New
  contracts `ResumeProfile`, `MatchReport`, `TailorDraft`, `CriticVerdict`; new port error
  `CheckpointStoreError`; new dependency `agent-framework-core`. The Worker now prints its own INFO lines.
  Verified live: killed after the Reader's checkpoint, restarted, finished in 12 s with no model call. 206 tests.
  Branch `feat/p2-01-workflow-checkpoints` is not pushed; it is cut from `docs/p1-06-close` (pushed, not merged).

## Next (stories in `docs/backlog.md`; run `/next`)

1. P2-02 Reader agent and safety check.
2. P2-03 Profile step with vectors in DocumentDB.

## Open questions

- ADR still missing for "call Dapr over HTTP with `httpx`, no SDK" and "ports live in `packages/ports`"; P1-04
  built on both (`packages/dapr`). Same ADR could record `keyPrefix: none` + `run:` keys on the shared store.
- The blueprint draws Reader and Profile in parallel; the skeleton runs them in sequence (ADR-0007). Fan out
  in P2-03?
- AGENTS.md §4 says prompts live in `packages/agents/prompts/`; they are in
  `packages/agents/src/careercrew_agents/prompts/` so they ship inside the package. Update the rule text?
- Branch protection on `main` is deferred while the repo is private; add it when the repo goes public.
- Three Dependabot pull requests (GitHub Actions major bumps) are open; update each branch, merge when green.
- Commit `e70f388` carries a `Co-Authored-By` trailer from before the no-attribution rule; left as is on purpose.
- `RunRequest.run_id` has no format in the contract; the Worker accepts any text as an ID (logs, state keys).
  Constrain it to 32 hex characters (a `schema_version` decision)?
- ADR for telemetry? App code imports `careercrew_telemetry` (not a port): OpenTelemetry is treated as
  vendor-neutral, and FastAPI's built-in tracing is used instead of the separate instrumentation package.

## Known issues

- Checkpoints are never deleted; the first one of a run holds the whole posting. No TTL yet (ADR-0007).
- A checkpoint is unusable after a step class is renamed or moved, the wiring changes, or a contract changes
  shape: the run starts again from the first step (logged as a warning).
- Checkpoints with pending requests are refused: P2-08 (human approval) must extend the checkpoint codec.
- The checkpoint index is read and rewritten with no concurrency check (same limit as run state).

- Repo lives on the Windows drive (`/mnt/c/...`), see ADR-0005: Docker bind mounts and file watching are slower.
  If hot reload lags, enable polling (`WATCHFILES_FORCE_POLLING=true`).
- A hand-started `ollama serve` in WSL can still shadow the Compose Ollama on `localhost:11434` even with the
  systemd unit disabled; see the runbook.
  It is happening now: the Worker and `make eval` need `MODEL_BASE_URL` set to another address until it is stopped.
- A run posted before the Worker has ever subscribed is dropped by RabbitMQ and stays `queued` (runbook).
- `qwen3:4b` on CPU takes 40 to 200 seconds per run and follows injected instructions unless the prompt
  repeats the task after the posting; the real defence is P2-02. Results are untrusted text.
- Run state writes have no concurrency check (no ETag): two deliveries of the same run, or a publish that timed
  out after the broker accepted it, can leave the last writer's status. Acceptable for Phase 1.
- The API still drops its own INFO log lines (uvicorn sets up only its loggers); the Worker prints them now.
- One live Reader call took 368 s although `MODEL_TIMEOUT_SECONDS` is 300 and the run did not fail. Not
  investigated; a guess is the OpenAI SDK retrying after a timeout.
- No workflow step emits an AG-UI event yet (P2-07); each has a `step <name>` span. Only traces are exported: no metrics or logs in Aspire yet.
- The Dapr sidecars' spans do not carry `run_id`; find a run by the services' spans (runbook).
- The model call's HTTP request has no span of its own (`httpx2` is not instrumented); the `chat` span covers it.
