# Project state

> Living file. Update it at the end of every task (`/update-state`). AI assistants read it first.

**Last updated:** 2026-10-03
**Current phase:** Phase 1 — Local foundation (3–8 Oct)
**Next milestone:** `POST /runs` reaches the Worker over Dapr pub/sub, calls Ollama, saves a result; full trace visible.

## Done

- Blueprint locked and committed to `docs/blueprint/` (online source: CareerCrew — Project Blueprint).
- Repo scaffold: AI rules (`AGENTS.md`, `CLAUDE.md`), Claude Code settings, Compose stack,
  Dapr components (local + Azure templates), contracts package, CI, issue/PR templates, ADRs 0001–0006.

## Next (Phase 1 tasks, from `docs/blueprint/03-build-plan.md`)

1. One-time WSL setup (uv, make, Dapr CLI); `make setup` and `make check` pass.
2. Local stack up: `make up` (Compose + `dapr init`); all services healthy.
3. API service: FastAPI `POST /runs`, `GET /health`, publishes to Dapr `jobs`.
4. Worker service: subscribes to `jobs`, calls Ollama once, saves result via Dapr `statestore`.
5. OpenTelemetry in API and Worker; one trace spans API → Worker → model in the Aspire Dashboard.

## Open questions

- Confirm the DocumentDB local image name and port in the DocumentDB README (`compose.yaml` has a placeholder).
- Set your GitHub username in `.github/CODEOWNERS`.

## Known issues

- Repo lives on the Windows drive (`/mnt/c/...`), see ADR-0005: Docker bind mounts and file watching are slower.
  If hot reload lags, enable polling (`WATCHFILES_FORCE_POLLING=true`).
