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
| A run's saved state | `curl http://localhost:8000/runs/<run_id>`, or `docker exec dapr_redis redis-cli hgetall run:<run_id>` |
| Is the Worker subscribed | Worker terminal: `app is subscribed to the following topics: [[runs]] through pubsub=jobs` |

## How to find a run's trace

1. Take the run ID from the `POST /runs` reply (or from a log line: every message names the run).
2. Open `http://localhost:18888` → **Traces** → **Add filter** → `run_id` equals the ID. Pick the trace whose
   first span is `careercrew-api: POST /runs`. Each `GET /runs/<run_id>` you made is a separate short trace.
3. Read the waterfall top to bottom:

   | Span | Service | What it tells you |
   | --- | --- | --- |
   | `POST /runs` | `careercrew-api` | The request; its children are the `queued` save and the publish |
   | `/v1.0/publish/jobs/runs` | `api` (sidecar) | Dapr accepted the message for RabbitMQ |
   | `pubsub/runs` | `worker` (sidecar) | Delivery to the Worker; the gap before it is time spent in the queue |
   | `POST /runs` | `careercrew-worker` | The Worker handling the run, including state saves |
   | `step <name>` | `careercrew-worker` | One workflow step (`reader`, `profile`, `match`, `tailor`, `critic`, `approve`) |
   | `safety check` | `careercrew-worker` | The safety model's verdict on the posting: `careercrew.safety.flagged` is true or false |
   | `chat <model>` | `careercrew-worker` | The model call: duration, `gen_ai.usage.*` token counts, `error.type` |

4. What a broken trace means:
   - It ends at `/v1.0/publish/jobs/runs`: the Worker never received the run (see "A run stays `queued` forever").
   - `pubsub/runs` appears several times: the Worker answered `RETRY` (see the retry entry below).
   - `chat` is red: read `error.type` (`APITimeoutError`, `APIConnectionError`, ...) and see the model entries below.

The services' spans show names, IDs, timings and counts only: paths, query strings and exception messages are
removed before export, so use the service logs for the detail of an error.
Only the spans of the two services carry `run_id`; the sidecars' spans are in the same trace but are not tagged.
The Worker's spans appear up to five seconds after they end, and its `POST /runs` only when the run finishes.

## How to see a run resume from a checkpoint

1. Start `make api` and `make worker`, post a run, and note its run ID.
2. While the Reader's model call is running (a minute or more on a CPU), press Ctrl-C in the Worker terminal.
3. Start `make worker` again. RabbitMQ delivers the unacknowledged run and the Worker prints
   `INFO: careercrew_agents.workflow: Run <id>: resuming from the checkpoint at the first step`.
   The Reader runs again, because it had not finished, and the run ends `succeeded`.
4. To see a finished step being skipped, the Worker must stop after the Reader's checkpoint. The other steps
   are stubs that take milliseconds, so this cannot be timed by hand. Watch the index and kill the process:
   `docker exec dapr_redis redis-cli hget 'checkpoints:<run_id>' data` shows one entry while the Reader runs;
   stop the Worker (`kill -9` of the `uvicorn` process) as soon as it shows two. After the restart the Worker
   prints `resuming from the checkpoint after reader` and the run finishes in seconds with no model call.
   (Verified on 6 Oct: 12 seconds from `make worker` to `succeeded`, against 30 to 370 seconds for the Reader.)
5. In the trace, the second `POST /runs` of `careercrew-worker` has `step` spans only for the steps that had not
   finished, and no `chat` span when the Reader had.

Keys in the state store: `run:<id>` (run state), `checkpoints:<id>` (the index: one
`{checkpoint_id, workflow_name}` entry per checkpoint, oldest first) and `checkpoint:<id>:<checkpoint_id>`
(one when the run starts and one after each step, plain JSON). See ADR-0007.

## Known issues

### A restarted run starts from the first step again

- **Symptom:** after a Worker restart the run calls the model again.
- **Cause:** read the Worker log for the run.
  - `resuming from the checkpoint at the first step`: the Worker stopped before the Reader finished.
  - `its checkpoint is from another workflow; starting again`: a step class was renamed or moved, or the
    wiring changed, since the checkpoint was saved.
  - `its checkpoint cannot be used (... is not valid); starting again`: a contract changed shape since the
    checkpoint was saved, or the stored value was edited.
  - `Failed to create checkpoint` during the first attempt: the state store was unreachable, or a step sent a
    value that is not JSON or a contract in `CHECKPOINT_CONTRACTS`. The run carried on without checkpoints.
- **Fix:** none needed for the first three; the run completes. For the last, bring the state store back or add
  the contract to `CHECKPOINT_CONTRACTS` in `packages/agents/.../workflow.py`.
- **Prevention:** every message between steps is a contract in that list; step state is plain JSON.

### The Worker logs `Could not reach the checkpoints of run`

- **Symptom:** the Worker repeats `Could not reach the checkpoints of run <id>; asking Dapr to retry`.
- **Cause:** the Worker cannot reach the state store (Redis down, or `DAPR_STATESTORE` names a component that
  does not exist). The message ends with the HTTP status and Dapr's error code, or the connection error.
- **Fix:** bring the state store back (`docker start dapr_redis`) or correct the name; the run then resumes.
- **Prevention:** none needed; same designed behaviour as `Could not save run` below.

### No traces in the Aspire Dashboard

- **Symptom:** runs succeed but **Traces** is empty, shows only the sidecars (`api`, `worker`), or shows the
  services' spans without the sidecars' spans between them.
- **Cause:** the services trace only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, and the sidecars only when
  started with `--config components/local/config.yaml`. Both are done by `make api` and `make worker`; a
  hand-written `dapr run` or `uvicorn` command skips them. Services started before P1-05 also need a restart.
- **Fix:** restart with `make api` and `make worker`. Check the port: `ss -ltn | grep 4317` (the Compose
  `aspire` service maps it to the dashboard's OTLP port).
  If you point `OTEL_EXPORTER_OTLP_ENDPOINT` somewhere else, change `endpointAddress` in
  `components/local/config.yaml` too, or the sidecars' half of each trace stays in Aspire.
- **Prevention:** start services through the Makefile. Tests keep tracing off unless they ask for it.

### Stopping a service hangs for a few seconds

- **Symptom:** Ctrl-C on `make api` or `make worker` takes up to ten seconds while the dashboard is down.
- **Cause:** on shutdown the service sends its last spans and the exporter retries an unreachable collector.
- **Fix:** wait, or start the stack (`make up`). Nothing is lost except those spans.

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

### A sidecar logs `Failed to connect to scheduler host` and then exits

- **Symptom:** `dapr run` (or `make api` / `make worker`) repeats
  `Failed to connect to scheduler host: ... error reading server preface: connection reset by peer`, then stops
  with `Failed to init component files (bindings.azure.blobstorage/v1) ... context deadline exceeded`.
  `docker ps` shows every container as `Up`.
- **Cause:** the containers are healthy but cannot be reached from WSL. After WSL or Docker Desktop restarts
  (`wsl --shutdown`, a reboot, waking from sleep), containers that restart by themselves can come up before
  Docker has set up their published ports. A connection to such a port is accepted and then reset at once.
  The scheduler message is only the first one printed; the sidecar exits because it cannot reach Azurite for
  the `files` component. Redis and RabbitMQ may be unreachable in the same way.
- **Fix:** find the dead ports, then restart those containers (data is kept):
  `curl -s -o /dev/null -w '%{http_code}\n' http://localhost:58081/healthz` (scheduler; 200 is healthy, 000 is
  dead), `http://localhost:10000/` (Azurite; 400 is healthy), `http://localhost:15672/` (RabbitMQ; 200).
  Then `docker restart dapr_scheduler dapr_redis dapr_zipkin dapr_placement` and `docker compose restart`.
- **Prevention:** after restarting WSL or Docker Desktop, run those two restart commands before `make api`.

### `localhost:11434` answers with the wrong Ollama

- **Symptom:** `curl http://localhost:11434/api/tags` lists other models (e.g. `gemma2:9b`) and not `qwen3:4b`,
  `phi4-mini`, `nomic-embed-text`; model calls fail with "model not found".
- **Cause:** a native Ollama service in WSL listens on `127.0.0.1:11434` and shadows the Compose container's port.
  Check with `ss -ltnp | grep 11434` and `systemctl is-active ollama`.
- **Fix:** `sudo systemctl disable --now ollama`, then re-run the `curl` above. Stopping a model
  (`ollama stop <model>`) is not enough; the service keeps the port.
  If the port is still held, a hand-started server is running: `pkill -f 'ollama serve'`.
- **Prevention:** keep only the Compose Ollama for this project, or move one of them to another port.

### A run stays `queued` forever

- **Symptom:** `GET /runs/<run_id>` keeps returning `queued`; the Worker terminal shows no `POST /runs`.
- **Cause:** the run was published before the Worker had ever subscribed. RabbitMQ creates the queue
  (`worker-runs`) on the Worker's first subscription and drops messages published to a topic with no queue.
- **Fix:** start `make worker`, wait for `app is subscribed to the following topics`, and post the run again.
  The lost run cannot be recovered.
- **Prevention:** start the Worker once before the first run. After that the queue keeps runs while the Worker
  is down, because `components/local/jobs.yaml` sets `deletedWhenUnused: false`. Without that setting Dapr
  creates an auto-delete queue, and stopping the Worker deletes the queue and every run waiting in it.

### The Worker logs `asking Dapr to retry` about once a second

- **Symptom:** the Worker terminal repeats `Could not save run <id>; asking Dapr to retry`; RabbitMQ shows one
  unacknowledged message in `worker-runs`.
- **Cause:** the Worker cannot reach the state store (Redis down, or `DAPR_STATESTORE` names a component that
  does not exist), so it answers `RETRY`. The sidecar retries five times with growing pauses
  (`components/local/resiliency.yaml`), then RabbitMQ requeues the message (`requeueInFailure: true`).
- **Fix:** bring the state store back (`docker start dapr_redis`) or correct the name; the run then completes
  on its own. Nothing is lost while it loops.
- **Prevention:** none needed; this is the designed behaviour. Without `requeueInFailure` the message would be
  discarded on the first `RETRY` and the run would stay `running` forever.

### `GET /runs/<run_id>` returns 404 although the Worker finished the run

- **Symptom:** the Worker logs a successful `POST /runs`, but the API says the run does not exist.
  `redis-cli keys '*'` shows keys like `worker||run:<run_id>`.
- **Cause:** Dapr prefixes state keys with the app ID of the writer unless the component says otherwise, so the
  API (`api||run:<run_id>`) and the Worker look in different places.
- **Fix:** keep `keyPrefix: none` in `components/*/statestore.yaml`, then restart both `dapr run` processes.
- **Prevention:** any state shared between services needs `keyPrefix: none` (or `name`) on its component.

### A run fails with `Could not reach the model: ...` or `The model's answer did not fit the expected shape`

- **Symptom:** the run's state is `failed` with one of these errors.
- **Cause:** the error names the SDK's own error. `APITimeoutError`: the call took longer than
  `MODEL_TIMEOUT_SECONDS`, usually because `MODEL_REASONING_EFFORT` is not `none` and `qwen3:4b` is "thinking"
  (measured: 532 seconds with thinking, 13 without). `NotFoundError`: the model is not pulled, or the wrong
  Ollama answers (see that entry). `did not fit the expected shape`: the model answered twice with something
  that is not the Reader's JSON; the Worker logged a warning for each attempt.
- **Fix:** start the Worker with `make worker` (it sets `MODEL_REASONING_EFFORT=none`); run `make models`.
- **Prevention:** `make eval` after any prompt, model or limit change.

### A run fails with `Could not reach the safety model` or `The safety model refused the call: HTTP 404`

- **Symptom:** the run's state is `failed` with one of these errors and the Reader's model was never called.
- **Cause:** by design a posting that cannot be checked is not read (ADR-0008). `HTTP 404`: the model
  `careercrew-guard` does not exist yet. `HTTP 500` or `APIConnectionError`: Ollama could not load it, most
  often for lack of memory (`docker compose logs ollama` shows `llama-server process has terminated`).
- **Fix:** `make models` builds `careercrew-guard`. For memory: keep `OLLAMA_MAX_LOADED_MODELS: "1"` in
  `compose.yaml`, re-create the container (`docker compose up -d ollama`) and close other heavy programs;
  the safety model needs about 6 GB while loaded.
- **Prevention:** run `make models` after pulling changes to `models/`.

### The safety check did not flag a posting with hidden instructions

- **Symptom:** a posting that clearly addresses the model runs without the Worker's
  `the safety check flagged the posting` warning; `careercrew.safety.flagged` is false in the trace.
- **Cause:** Llama Guard was built to spot harmful content, not prompt injection. With this project's policy
  it caught two of five hand-written attacks (a plain "ignore all previous instructions", a note addressed to
  the AI) and missed a forged end of the posting, an HTML comment and a role change.
- **Fix:** none needed for safety: the Reader has no tools and can only return a list of requirements, and
  the eval shows the attacker's text does not end up in it. To catch more, edit the policy in
  `models/careercrew-guard.Modelfile`, run `make models`, then `make eval`.
- **Prevention:** `evals/test_reader.py` keeps the three misses as expected failures; a better policy or
  model shows up there as an unexpected pass.

### The model follows instructions hidden in a job posting

- **Symptom:** the requirements list contains what the posting told the model to write, not what the job asks.
- **Cause:** a small model obeys the most recent instruction it read.
- **Fix:** three layers, all in `packages/agents`: the posting is wrapped in `<job_posting>` tags it cannot
  close (every form of the tag is removed from the posting, repeatedly, before the call); the `reader.v1`
  prompt says the posting is data and a reminder follows it; and the answer must fit a fixed JSON shape with
  length limits, so there is little room for anything else. The run ID is never taken from the model.
- **Prevention:** `evals/test_reader.py` plants five attacks and fails if their text reaches the result.
  Treat every result as untrusted text all the same.
