# Project state

> Living file. Update it at the end of every task (`/update-state`). AI assistants read it first.

**Last updated:** 2026-10-04
**Current phase:** Phase 1 — Local foundation (3–8 Oct)
**Next milestone:** one trace in the Aspire Dashboard shows a run end to end (API → Dapr → Worker → model).

## Done

- Blueprint locked and committed to `docs/blueprint/` (online source: CareerCrew — Project Blueprint).
- Repo scaffold: AI rules (`AGENTS.md`, `CLAUDE.md`), Claude Code settings, Compose stack,
  Dapr components (local + Azure templates), contracts package, CI, issue/PR templates, ADRs 0001–0006.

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

## Next (stories in `docs/backlog.md`; run `/next`)

1. P1-05 One trace across the system.
2. P1-06 Repo on GitHub with CI.
3. P2-01 Agent Framework workflow with checkpoints (after Phase 1).

## Open questions

- Set your GitHub username in `.github/CODEOWNERS` (story P1-06).

- ADR still missing for "call Dapr over HTTP with `httpx`, no SDK" and "ports live in `packages/ports`"; P1-04
  built on both (`packages/dapr`). Same ADR could record `keyPrefix: none` + `run:` keys on the shared store.
- AGENTS.md §4 says prompts live in `packages/agents/prompts/`; they are in
  `packages/agents/src/careercrew_agents/prompts/` so they ship inside the package. Update the rule text?
- `feat/p1-03-api-runs` and `feat/p1-04-worker-processes-run` (stacked on it) are not merged into `main`.
- `.venv` runs Python 3.14 but AGENTS.md says 3.12; pin with `.python-version`?

## Known issues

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
- The Worker emits no OpenTelemetry span or AG-UI event yet (P1-05, P2-07).
