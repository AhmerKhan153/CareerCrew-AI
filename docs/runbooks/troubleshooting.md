# Troubleshooting runbook

Add an entry every time something new breaks. Format: **Symptom → Cause → Fix → Prevention**.

## How to gather evidence

| What | Command / place |
| --- | --- |
| Which services are up | `docker compose ps` and `dapr list` |
| Service logs | `docker compose logs <service> --tail 100` |
| Dapr sidecar logs | the terminal running `dapr run`, or `dapr logs --app-id <id>` (Kubernetes) |
| One run end to end | Aspire Dashboard at `http://localhost:18888` → Traces → filter by run ID |
| RabbitMQ queues | `http://localhost:15672` (guest / guest, local only) |
| Model server | `curl http://localhost:11434/api/tags` |

## Known issues

### Slow builds or hot reload on the Windows drive

- **Symptom:** file changes take seconds to be noticed; `uv sync` or Docker builds are slow.
- **Cause:** the repo lives on `/mnt/c` (Windows filesystem), see ADR-0005.
- **Fix:** set `WATCHFILES_FORCE_POLLING=true` in `.env` (already in `.env.example`).
- **Prevention:** if it becomes painful, move the repo to `~/projects/careercrew` inside WSL.

### Scripts fail with `/usr/bin/env: 'bash\r'`

- **Symptom:** shell scripts fail with `\r` errors.
- **Cause:** Windows line endings (CRLF).
- **Fix:** `git add --renormalize .` (the repo's `.gitattributes` enforces LF).
- **Prevention:** keep `.gitattributes`; set `git config --global core.autocrlf input` in WSL.
