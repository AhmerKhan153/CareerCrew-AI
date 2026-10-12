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
| Is the MCP server up | `curl http://localhost:8002/health`; its terminal prints `POST /mcp ... 200 OK` lines for each tool call |
| What the Match step found | Worker terminal: `the resume supports <n> of <m> requirements` |
| What a run did, step by step | `curl -N http://localhost:8000/runs/<run_id>/events`, or `docker exec dapr_redis redis-cli hget events:<run_id> data` |
| Is the Coach up | `curl http://localhost:8003/health`; its card: `curl http://localhost:8003/.well-known/agent-card.json` |
| Did the Coach answer | Worker terminal: no line when it did; `no interview questions: <reason>` when it did not. In the trace: `careercrew.coach.answered` on `step coach` |
| What the Tailor and Critic did | Worker terminal: `the Tailor changed <n> of <m> lines`, `the Critic refused <n> of <m> changes in round <r>`, `<n> of <m> changes left out` |
| Was a resume stored | Worker terminal: `Stored resume <resume_id>: <n> lines`, or `is already stored; not reading it again` |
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
   | `embeddings <model>` | `careercrew-worker` | The resume's lines being turned into vectors; absent when the resume was already stored |
   | `execute_tool <tool>` | `careercrew-mcp` | One tool call on the MCP server, under `step match`; its child `embeddings` is the query. It has no `run_id` (the ID stays in the Worker): find it through the run's trace |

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

## How to put a resume in the local file store

`POST /runs` takes the name of a file that is already in the `files` store; nothing uploads one yet. Locally
the store is the `careercrew` container in Azurite, reached through the Dapr `files` binding.

1. Start `make worker` (any sidecar with the `files` component will do; the Worker's listens on 3501).
2. Send the file, Base64-encoded, with the name the run will use:

   ```bash
   printf '{"operation":"create","metadata":{"blobName":"resumes/sample_resume.docx"},"data":"%s"}' \
     "$(base64 -w0 apps/worker/tests/fixtures/sample_resume.docx)" |
     curl -X POST http://localhost:3501/v1.0/bindings/files -H 'content-type: application/json' --data-binary @-
   ```

   The reply names the blob. The same call with `"operation":"get"` and no `data` returns the file's bytes.
3. Post a run with `"resume_file": "resumes/sample_resume.docx"`. The Worker prints
   `Stored resume <resume_id>: 9 lines` the first time and `is already stored; not reading it again` after
   that: the resume's ID is the SHA-256 of the file's bytes, so a changed file is a new resume.
   (Verified on 11 Oct: a new file was stored as 10 lines; the sample, stored earlier, was skipped.)

To check that stored lines can be found by meaning, export `DOCUMENTDB_URI` (see `.env.example`) and run
`uv run pytest evals/test_profile.py`. It uses its own database, `careercrew_eval`, and drops it afterwards.

## Known issues

### A run fails with `The resume file was not found`, `Only DOCX files can be read for now` or `The resume has no lines of text`

- **Symptom:** the run's state is `failed` with one of these errors, or with one of the others listed here.
- **Cause:** the Profile step could not turn `resume_file` into lines. `not found`: no file of that name is in
  the `files` store; this comes first, so a `.pdf` name that was never uploaded says this too. `Only DOCX`: the
  name does not end in `.docx` (PDF needs Docling's layout models, which are not installed).
  `The file is larger than 5242880 bytes`: over the 5 MB limit. `The file is not a DOCX document that can be
  read`: the bytes are something else under a `.docx` name. `The file has no text`: an empty document.
  `The resume has no lines of text`: the document has only headings. `The resume has more than 400 lines`:
  not a resume.
- **Fix:** upload the file under the name the run uses (see "How to put a resume in the local file store");
  save a PDF as DOCX first.
- **Prevention:** none yet; an upload endpoint that checks the format comes with the web app.

### A run fails with `Dapr refused to read the secret documentdb-uri` or `Could not store resume <id>: ...`

- **Symptom:** the run's state is `failed` with one of these errors, or with `Could not look up resume <id>: ...`.
  The Reader's model call was made first, so the run took a minute before failing.
- **Cause:** the Worker connects to DocumentDB when the first run needs it, with an address it reads from the
  Dapr `secrets` store. `refused to read the secret` or `is empty or not text`: `secrets/local.json` has no
  `documentdb-uri` entry (a file made before P2-03), or `DOCUMENTDB_URI_SECRET` names another one.
  `ServerSelectionTimeoutError`: the database is not reachable (`docker compose ps documentdb`), or the address
  lacks `tls=true&tlsAllowInvalidCertificates=true`. `OperationFailure`: the database refused the command, most
  often a wrong user or password. Only the error's type is shown, because the driver's message can quote the
  address.
- **Fix:** make sure `secrets/local.json` has a `documentdb-uri` entry: the whole `mongodb://` address of the
  local DocumentDB, with its user and password and the two TLS options. Restart `make worker` (the sidecar
  reads the file at start) and post the run again; nothing is retried by itself.
- **Prevention:** `make setup` only copies `secrets/local.example.json` when `secrets/local.json` does not
  exist, so a new secret has to be added to an existing file by hand.

### A run fails with `Could not reach the resume tools: ...` or `The resume tool search_resume failed: ...`

- **Symptom:** the run's state is `failed` with one of these errors, after the Reader and Profile steps.
- **Cause:** the Match step calls the MCP server at `MCP_URL`. `Could not reach ... ConnectError`: the server
  is not running. `... MCPError <code>`: something answered, but not as the MCP server should: a wrong path
  in `MCP_URL` (it must end in `/mcp`), a host name the server does not answer to (see the next entry), a
  server error, or no answer within `MCP_TIMEOUT_SECONDS`; the first call of a run waits while Ollama swaps
  the chat model for the embedding model. The Worker logs the same line as a warning; the MCP server's
  terminal shows the request and its status. `search_resume failed`: the
  server answered with an error, and the text after it is the server's own reason: `Dapr refused to read the
  secret documentdb-uri`, `Could not search resume <id>: ...` (see the entry on the resume store) or
  `Could not reach the embedding model`. `Error executing tool search_resume` with nothing after it is a bug
  in the server; its terminal has the stack trace.
- **Fix:** start `make mcp` and post the run again. Raise `MCP_TIMEOUT_SECONDS` on a slow machine.
- **Prevention:** start all three services before posting a run: `make api`, `make worker`, `make mcp`.

### The MCP server answers `421 Invalid Host header` or `403 Invalid Origin header`

- **Symptom:** a client other than the Worker (a browser tool, a container, another machine) gets one of these.
- **Cause:** by design. The server has no sign-in yet, so it answers only to this machine's own names
  (`127.0.0.1`, `localhost`) plus those in `MCP_ALLOWED_HOSTS`, and refuses calls that a page on another
  site made. A container that reaches it as `host.docker.internal` sends that name as `Host`.
- **Fix:** call it as `http://localhost:8002/mcp` from the same machine.
- **Prevention:** do not open the server to a network before it has sign-in (Phase 3).

### A run stays `waiting_for_approval`

- **Symptom:** `GET /runs/<run_id>` keeps answering `waiting_for_approval`; nothing happens in the Worker.
- **Cause:** by design the run waits until its owner decides (ADR-0014); there is no timeout. If a decision
  was sent and the run still waits: `POST /runs/<id>/decision` answered 503 (the queue was down; the run was
  put back to waiting), or 422 (a rejected line is not among the proposed ones). If the API answered 202
  and the state is `running` but nothing moves: the Worker was not subscribed to `decisions` when the
  decision was published (it started for the first time after P2-08, or is down), so RabbitMQ dropped or
  holds it.
- **Fix:** send the decision (README, "Approve the changes and get the DOCX"). A decision that was accepted
  but lost cannot be sent again, because the run no longer counts as waiting: start `make worker` and post
  the run again.
- **Prevention:** start the Worker once after pulling P2-08, before the first decision, so that the
  `worker-decisions` queue exists (same rule as for `runs`).

### The DOCX is missing a change that was accepted

- **Symptom:** the result's `lines_not_in_file` lists a line, and the file has the old wording there.
- **Cause:** the writer finds a line in the file by its text. It was not found: the line is a table row or
  was longer than 500 characters when it was stored, the parser changed its characters, or the file in the
  store was replaced since the resume was profiled.
- **Fix:** none automatic; edit that line by hand. The other accepted changes are in the file.
- **Prevention:** none yet. A changed file is a new resume (its ID is the file's hash): post a new run.

### Mission Control shows nothing, or stops updating

- **Symptom:** the page stays on "Waiting for the Worker", shows "The live stream stopped", or the steps do
  not light up.
- **Cause:** read it from the outside in. The page cannot reach the API: `make api` is not running, or it
  listens elsewhere than `API_URL` (check `curl http://localhost:5173/api/health`). "Waiting for the Worker"
  with an empty timeline: the run is queued and no Worker has picked it up (`make worker`). "The live stream
  stopped": the API closed the stream (it was restarted, the state store was unreachable, or nothing happened
  for fifteen minutes); reload the page, it replays the run from its first event. Steps light up but the run
  never ends: look at the Worker's terminal; the run's state, not the page, says how a run ended.
- **Fix:** start the missing service and reload. Compare with the stream itself:
  `curl -N http://localhost:8000/runs/<run_id>/events`.
- **Prevention:** start all services before opening the page: `make api`, `make worker`, `make mcp`,
  `make coach`, `make web`.

### A run succeeds but `interview` is null

- **Symptom:** the run's `result` has the tailored resume and `"interview": null`; the Worker logged
  `no interview questions: <reason>`.
- **Cause:** by design the Coach is optional for a run. `Could not ask the Coach: AgentCardResolutionError`:
  the Coach is not running at `COACH_URL`, or that address serves no Agent Card. `... InternalError`: the
  Coach was reached but its model call failed; its own terminal has the reason. `... A2AClientTimeoutError`:
  it took longer than `COACH_TIMEOUT_SECONDS` (300; one model call per gap, up to eight, and Ollama may swap
  models first), and the Coach keeps working on an answer nobody waits for. `The Coach's answer is not
  InterviewQuestions`, `answered about another run`, `card sends messages to another address` or another
  error type: something else answers at that address, or the card names a different host.
- **Fix:** start `make coach` and post the run again. An `"interview"` with an empty `questions` list is not
  an error: the resume supported every requirement, so nothing was asked.
- **Prevention:** start all four services before posting a run: `make api`, `make worker`, `make mcp`,
  `make coach`.

### The tailored resume has few changes, or none

- **Symptom:** the run succeeds but `result` has an empty or short `change_log`.
- **Cause:** read the Worker's lines for the run. `the resume supports 0 of <m> requirements`: nothing matched,
  so there was nothing to reword. `the Tailor changed 0 of <m> lines`: the model returned the lines unchanged.
  `the Critic refused ...` in every round and then `changes left out`: the Critic kept refusing. It errs on the
  strict side and wrongly refuses about one honest rewording in four (ADR-0011); a refused change is dropped,
  so the resume's own line stands.
- **Fix:** none needed for safety. For a fuller result, try a stronger Critic model of another family in
  `MODEL_CRITIC`, then run `uv run pytest evals/test_critic.py` both ways: fake claims refused, honest
  rewordings accepted.
- **Prevention:** change `critic.v1` or its reminder only with the eval: two small wording changes made the
  Critic refuse everything, and one made it approve most fake claims.

### The Worker does not start: `MODEL_CRITIC must not be the same model as MODEL_TAILOR`

- **Symptom:** `make worker` stops at start-up with this error.
- **Cause:** by design. The Critic exists to catch the Tailor's mistakes, so it must be another model
  (AGENTS.md §3 asks for another family; only "the same model" can be checked from a name).
- **Fix:** set `MODEL_CRITIC` to a model of another family (`phi4-mini` locally).

### The match report calls a requirement met that the resume does not support

- **Symptom:** a requirement is in `met` although the evidence line says something else, for example
  "Fluent in Japanese" met by "Fluent in English and Urdu" (score 0.68).
- **Cause:** the Match step compares meaning with an embedding model. Two sentences on the same subject score
  high whatever they claim. Measured on the sample resume on 11 Oct: lines that support a requirement score
  0.60 to 0.83, unrelated ones 0.37 to 0.52, and that same-subject miss 0.68.
- **Fix:** none in this step. Raising `MATCH_MIN_SCORE` above 0.60 starts losing true matches ("Python"
  against a skills line scores 0.60). The Critic reads the evidence lines themselves (P2-05).
- **Prevention:** `evals/test_match.py` keeps this case as an expected failure and checks that the default
  score still separates the others.

### Storing a resume fails after `MODEL_EMBEDDING` was changed

- **Symptom:** expected, not seen yet: `Could not store resume <id>: OperationFailure` for every new resume
  after switching to an embedding model whose vectors have another length.
- **Cause:** the vector index on `resume_lines` is created with the length of the first vector ever stored
  (768 for `nomic-embed-text`) and is shared by every resume. A model of the same length needs nothing: each
  resume is embedded again on its next run, because the profile records which model made its vectors.
- **Fix:** drop the `resume_lines` collection (or its `vector` index) in the `careercrew` database; resumes are
  stored again on their next run.
- **Prevention:** treat a change of embedding model as a data migration (ADR-0009).

### A run fails with `Could not reach the embedding model` or `The embedding model refused the call: HTTP 404`

- **Symptom:** the run's state is `failed` with one of these errors after the Reader finished.
- **Cause:** `HTTP 404`: `nomic-embed-text` is not pulled, or `MODEL_EMBEDDING` names a model the server does
  not have. `APIConnectionError`: Ollama is down or the wrong one answers (see that entry).
- **Fix:** `make models`; check `curl http://localhost:11434/api/tags`.
- **Prevention:** run `make models` after changing any `MODEL_*` setting.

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
