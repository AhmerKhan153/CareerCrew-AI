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

### `docker` not found in WSL

- **Symptom:** `The command 'docker' could not be found in this WSL 2 distro.` `make up` and `docker compose ps` fail.
- **Cause:** Docker Desktop is not running, or WSL integration is off for this distro.
- **Fix:** start Docker Desktop; Settings → Resources → WSL Integration → enable the distro → Apply & Restart.
- **Prevention:** start Docker Desktop before `make up`; check with `docker version`.

### `localhost:11434` answers with the wrong Ollama

- **Symptom:** `curl http://localhost:11434/api/tags` lists other models (e.g. `gemma2:9b`) and not `qwen3:4b`,
  `phi4-mini`, `nomic-embed-text`; model calls fail with "model not found".
- **Cause:** a native Ollama service in WSL listens on `127.0.0.1:11434` and shadows the Compose container's port.
  Check with `ss -ltnp | grep 11434` and `systemctl is-active ollama`.
- **Fix:** `sudo systemctl disable --now ollama`, then re-run the `curl` above. Stopping a model
  (`ollama stop <model>`) is not enough; the service keeps the port.
  If the port is still held, a hand-started server is running: `pkill -f 'ollama serve'`.
- **Prevention:** keep only the Compose Ollama for this project, or move one of them to another port.
