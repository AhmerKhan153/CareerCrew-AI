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
# 200 {"schema_version":"1","run_id":"...","status":"succeeded","result":"{...the tailored resume...}","error":null}
```

The Worker's sidecar subscribes to the `runs` topic and delivers each run to the Worker over HTTP. The Worker
runs it as an Agent Framework workflow: Reader → Profile → Match → Tailor ⇄ Critic → Approve. For now the
steps do real work: Approve asks you which changes to keep and waits, Export writes them into a DOCX,
and Coach follows. The Reader first asks a safety
model (Llama Guard) whether the posting carries hidden instructions, then a model with **no tools** lists the
role title and requirements as `JobRequirements`. A flagged
posting is still read (the Worker logs a warning); see ADR-0008 for why. The Worker saves `queued` → `running` → `succeeded` or `failed` in the Dapr `statestore`
(Redis locally). `GET /runs/{run_id}` on the API reads that state; an unknown run returns 404.

The Profile step makes the resume searchable (ADR-0009). It reads the DOCX from the Dapr `files` binding,
turns it into Markdown with Docling, and splits that into lines: one per paragraph, list item or table row,
each with the headings it stood under. An embedding model turns every line into a vector, and lines and
vectors go to DocumentDB through `pymongo` (collections `profiles` and `resume_lines`, with a vector index).
The resume's ID is the SHA-256 of the file, so the same file is read and embedded once; only that ID travels
on to the next step. No model reads the resume here. A resume that cannot be found or read fails the run.

The Match step asks, for every requirement the Reader found, which resume lines are closest in meaning to
it. It calls the `search_resume` tool on the MCP server (below) and sorts the requirements into met, with the
line numbers and scores as evidence, and gaps. A line counts from a score of `MATCH_MIN_SCORE` (0.55) up. That
is a measure of subject, not of truth: "Fluent in English and Urdu" scores 0.68 for "Fluent in Japanese".
The Critic will read the lines themselves (P2-05). The report is not shown yet; the Worker logs
`the resume supports <n> of <m> requirements`.

The Tailor rewords the evidence lines in the posting's words, one line per model call, and gives a reason
for each change. The Critic, a model of another family (`MODEL_CRITIC`), then compares every changed line with
the resume's own line, which the step fetches through `get_resume_line`, and refuses a rewording that adds or
loses a fact. Refused lines go back to the Tailor with the reason, for at most three rounds; what is still
refused then is left out, so the resume's own line stands. The run's `result` is a `RunResult` as JSON: the
tailored resume (the resume's ID and a change log of line number, new wording and reason, for the changes the
Critic supported) and the interview questions from the Coach (below).
Neither agent has tools. See ADR-0011 for what was measured: the Critic refused every planted claim in the
eval, and wrongly refuses about one honest rewording in four.

After every step the workflow saves a checkpoint in the same `statestore` (ADR-0007). Stop the Worker in the
middle of a run and start it again: the run is delivered again and continues after the last finished step
(the Worker logs `resuming from the checkpoint after <step>`).

- The models are chosen by `MODEL_BASE_URL`, `MODEL_READER`, `MODEL_SAFETY`, `MODEL_EMBEDDING`,
  `MODEL_TAILOR` and `MODEL_CRITIC` (which must not be the Tailor's model); any
  OpenAI-compatible server works. `make models` pulls them and builds `careercrew-guard` from `models/careercrew-guard.Modelfile`
  (about 5 GB more; 8 GB of memory is the minimum, and Ollama keeps one model loaded at a time).
- A run takes about four minutes on a CPU (measured: 244 seconds with two rounds and two interview
  questions): one model call per line for the Tailor and for the Critic, one per gap for the Coach, and
  Ollama swaps models between them. `make worker` sets `MODEL_REASONING_EFFORT=none` so `qwen3:4b` answers
  without minutes of "thinking"; `MODEL_TIMEOUT_SECONDS` (300) limits one call.
- Start the Worker once before posting the first run: RabbitMQ creates the queue when the Worker first
  subscribes, and drops anything published before that. Afterwards the queue keeps runs while the Worker is down.
- Runs are processed one at a time (`prefetchCount` in `components/local/jobs.yaml`). If the Worker cannot save
  a run's state it answers `RETRY` and Dapr delivers the run again (`components/local/resiliency.yaml`).
- The Worker reads the database address from the Dapr `secrets` store (the secret `documentdb-uri`, in
  `secrets/local.json` locally) when the first run needs it. Only DOCX resumes can be read for now.
- `make eval` runs the Reader, safety, Profile, Match, Tailor, Critic and Coach evals against the live
  models and the local DocumentDB (minutes; not part of `make check`). The Coach eval needs `make coach`
  running. The Profile eval needs `DOCUMENTDB_URI` exported (see
  `.env.example`); the Match eval needs `make mcp` running and the sample resume stored by one run.

### Approve the changes and get the DOCX

After the Critic, a run with supported changes stops and waits for you. Its status becomes
`waiting_for_approval` and its `result` holds the question: each proposed change next to the resume's own
line. In Mission Control this is the "Your decision" panel; with `curl`:

```bash
curl http://localhost:8000/runs/<run_id>                    # status: waiting_for_approval
curl -X POST http://localhost:8000/runs/<run_id>/decision \
  -H 'content-type: application/json' -d '{"rejected_lines": [4]}'   # every other change is accepted
```

The run then goes on from its checkpoint: it writes the accepted changes into a copy of your resume file
(`tailored/<run_id>.docx` in the file store, through the Dapr `files` binding), asks the Coach, and
finishes. The result names the file. To fetch it locally:

```bash
curl -X POST http://localhost:3501/v1.0/bindings/files -H 'content-type: application/json' \
  -d '{"operation":"get","metadata":{"blobName":"tailored/<run_id>.docx"}}' -o tailored.docx
```

- The pause is the workflow library's own: the question is saved in the run's checkpoint, so the run can
  wait for days and any Worker can go on with it. Nothing runs while it waits.
- A rejected line keeps the resume's own wording in the file. Rejecting everything writes no file.
- The file is your original with only the accepted lines replaced; layout and everything else stay. A line
  that cannot be found in the file (a table row the parser read differently, say) is left as it was and
  listed in the result as `lines_not_in_file`.
- A run with nothing to approve (no change passed the Critic) does not stop.
- The decision travels on its own topic (`DECISIONS_TOPIC`); a second decision on the same run gets 409.

### Run Mission Control (the web app)

```bash
make web-setup  # once: installs the web app's dependencies (needs Node.js 22)
make web        # http://localhost:5173 (needs `make api`; a run also needs the Worker, MCP server and Coach)
```

Mission Control is a React page that shows a run while it happens: a graph of the seven steps that light up
one after the other, a timeline of events with a link to each step's trace, the "Your decision" panel
when the run waits for you, and at the end the reworded lines, the file's name and the interview questions. You can start a run from it or paste the ID of an existing one; a page
opened in the middle of a run first replays what it missed.

How the events get there:

- The Worker records an event when a run and each step starts and finishes (`RunEvent`: names, a round, a
  time and a trace ID; never text from a posting, a resume or a model) in the Dapr `statestore`.
- The API streams them at `GET /runs/{run_id}/events` as **server-sent events**: one HTTP response that stays
  open while the server writes one message after another. Each message is an **AG-UI** event (`RUN_STARTED`,
  `STEP_STARTED`, `STEP_FINISHED`, `RUN_FINISHED`, `RUN_ERROR`), an open standard for what an agent back end
  tells a front end. Try it without the page: `curl -N http://localhost:8000/runs/<run_id>/events`.
- The API looks for new events once a second (`EVENTS_POLL_SECONDS`), so the page is at most a second behind.
- The page talks to `/api/...` on its own address and Vite's dev server passes that on to the API, so the
  API needs no cross-origin rules. There is no sign-in, and the page is for local use only for now.

`make web-check` type-checks, tests and builds the web app; CI runs it as its own job.

### Run the Interview Coach

```bash
make coach      # Interview Coach on http://localhost:8003 (needs `make up` and `make models`)

curl http://localhost:8003/.well-known/agent-card.json   # its Agent Card
```

The Coach is a separate agent service that the Worker calls over A2A (Agent2Agent), an open standard for
one agent calling another. An A2A agent publishes an **Agent Card**: a small JSON document that says who it
is, what it can do and where to send messages. The Worker's last step reads the card, sends the run's gaps
(the requirements the resume does not support) as one typed message, a `CoachRequest`, and gets back
`InterviewQuestions`: one question for each gap, with what a good answer would cover. The Coach writes them
with a model that has no tools (`MODEL_COACH`), one call per gap, at most eight gaps.

- The Worker knows only the Coach's address (`COACH_URL`) and the two contracts. How the Coach is built is
  its own business: it could be replaced by an agent in another language.
- The Coach is optional for a run. If it is down or answers with something else, the run still succeeds
  with the tailored resume and `"interview": null`, and the Worker logs `no interview questions: ...`.
- The Worker treats the answer as input from outside: it must be for the same run, and a question about
  something that was not asked is dropped. The questions are model output: untrusted text.
- It needs no Dapr sidecar: it keeps no state and reads no secret. There is no sign-in yet (Phase 3).

### Run the MCP server

```bash
make mcp        # MCP server on http://localhost:8002/mcp with its own Dapr sidecar (needs `make up`)
```

MCP (Model Context Protocol) is a standard way to offer tools to AI programs. This server offers two, both
read-only, over the stored resume lines:

| Tool | Arguments | Returns |
| --- | --- | --- |
| `search_resume` | `resume_id`, `query` (2 to 500 characters), `k` (1 to 10, default 3) | the `k` lines closest in meaning to `query`, each with a score |
| `get_resume_line` | `resume_id`, `n` (the line's position, from 0) | that line, or null |

`resume_id` is the SHA-256 of the resume file; the Worker logs it (`Stored resume <resume_id>`). The Match
step needs the server: start it before posting a run, or the run fails with
`Could not reach the resume tools: ConnectError`.

Try the tools by hand with MCP Inspector (needs Node.js): run `npx @modelcontextprotocol/inspector`, choose
the transport **Streamable HTTP**, enter `http://localhost:8002/mcp`, connect, and open **Tools**.

- Every call is one `POST /mcp` answered with JSON; the server keeps no session. `GET /health` is outside
  the protocol.
- There is no sign-in yet (Phase 3). The server listens on `127.0.0.1` only and refuses requests whose
  `Host` is not this machine's own name (add others with `MCP_ALLOWED_HOSTS`) or that carry another site's
  `Origin`, so a page from the internet cannot call it through your browser. A page served from `localhost`
  still can.
- Lines are text from the resume's author: treat every result as data, never as instructions.
- The query is embedded with `MODEL_EMBEDDING`, which must be the model the resume was stored with.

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
packages/models/        the OpenAI-compatible model client and the embedder, shared by the services
packages/documentdb/    MongoDB API adapter: resume lines and vector search (`pymongo`)
packages/agents/        the tailoring workflow and its steps; prompts as versioned files
apps/                   api, worker, mcp, coach (Python) and web (React + Vite)
components/             Dapr components: local/ and azure/
models/                 Ollama model files (the safety model's policy)
infra/                  Bicep modules (Phase 3)
evals/                  AI quality tests against the live local stack (`make eval`)
```
