# Project state

> Living file. Update it at the end of every task (`/update-state`). AI assistants read it first.

**Last updated:** 2026-10-03
**Current phase:** Phase 1 — Local foundation (3–8 Oct)
**Next milestone:** `POST /runs` reaches the Worker over Dapr pub/sub, calls Ollama, saves a result; full trace visible.

## Done

- Blueprint locked and committed to `docs/blueprint/` (online source: CareerCrew — Project Blueprint).
- Repo scaffold: AI rules (`AGENTS.md`, `CLAUDE.md`), Claude Code settings, Compose stack,
  Dapr components (local + Azure templates), contracts package, CI, issue/PR templates, ADRs 0001–0006.

- **P1-01 Project tooling works** (3 Oct): `make setup` and `make check` pass (6 tests); first commit on `main`.
- **P1-02 Local stack runs** (3 Oct): documentdb, rabbitmq, azurite, aspire, ollama and Dapr's Redis up; models
  `qwen3:4b`, `phi4-mini`, `nomic-embed-text` pulled; Azurite key in `secrets/local.json` (confirmed by the developer).

## Next (stories in `docs/backlog.md`; run `/next`)

1. P1-03 API service accepts a run — in progress (plan awaiting approval).
2. P1-04 Worker processes a run.
3. P1-05 One trace across the system.

## Open questions

- Set your GitHub username in `.github/CODEOWNERS` (story P1-06).

## Known issues

- Repo lives on the Windows drive (`/mnt/c/...`), see ADR-0005: Docker bind mounts and file watching are slower.
  If hot reload lags, enable polling (`WATCHFILES_FORCE_POLLING=true`).
- A native Ollama service in WSL (`systemctl` unit `ollama`, 127.0.0.1:11434) shadows the Compose Ollama on
  `localhost:11434`. Must be disabled before P1-04; see the runbook.
