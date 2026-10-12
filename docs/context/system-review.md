# CareerCrew system review

> First written on 2026-10-11 after P2-06; updated on 2026-10-12 after P2-08, when all of Phase 2 was done.
> It describes what is in the repository today, not what the blueprint plans.
> `docs/context/how-it-works.md` is an older walk-through and is partly out of date; this file replaces it
> for everything after P2-02.

## How to read this

| If you want to know | Read |
| --- | --- |
| What the app does in one minute | [1. What the system does](#1-what-the-system-does) |
| How the services talk to each other | [2. System diagrams](#2-system-diagrams) |
| What a folder is for and why it exists | [3. Folder by folder](#3-folder-by-folder) |
| Whether the tests check what the business needs | [4. Tests and evals](#4-tests-and-evals-and-what-they-are-worth) |
| An honest judgement of where the project stands | [5. Evaluation](#5-evaluation) |
| How to run it on your laptop | [6. Run it locally](#6-run-it-locally) |
| How to get it into Azure | [7. Cloud deployment](#7-cloud-deployment) |
| What to do next | [8. Recommended next steps](#8-recommended-next-steps) |

---

## 1. What the system does

You give it a resume (a DOCX file) and the text of a job posting. It works through the posting and the
resume, then stops and asks you which of its proposed changes you accept. After your decision it returns
three things:

1. **A tailored resume**: the resume lines you accepted, reworded to use the posting's words, each with a
   reason. Every reworded line was first checked against the original by a second model, so nothing
   invented gets through, and then shown to you next to the original.
2. **A DOCX file**: your original file with only the accepted lines replaced.
3. **Interview questions**: one question for each requirement of the posting that the resume does not cover.

You can watch all of it live in a web page, Mission Control. The work before your decision takes about
three minutes on a laptop CPU with free local models; the part after it takes under a minute.

### The eight steps of a run

| # | Step | Who does it | What happens |
| --- | --- | --- | --- |
| 1 | Reader | A model, no tools | The posting is checked for hidden instructions, then turned into a list of requirements |
| 2 | Profile | Code + embedding model | The resume is split into lines; each line is turned into a vector and stored |
| 3 | Match | Code + embedding model | For each requirement, the closest resume lines are found; a requirement is "met" or a "gap" |
| 4 | Tailor | A model, no tools | Each resume line that supports a requirement is reworded in the posting's words |
| 5 | Critic | Another model, no tools | Each reworded line is compared with the original; an added or lost fact is refused |
| 4–5 | Loop | Code | Refused lines go back to the Tailor, at most three rounds; what is still refused is dropped |
| 6 | Approve | Code, then you | Offers you the changes the Critic supported and **waits for your decision** |
| 7 | Export | Code | Writes the accepted changes into a copy of your DOCX file |
| 8 | Coach | Another service | Writes one interview question for each gap |

Three words used throughout:

- **Embedding**: a list of numbers (768 here) that a small model produces for a piece of text. Texts with
  similar meaning get similar numbers, so "find the resume line about database migrations" becomes "find
  the stored list of numbers closest to this one".
- **Port**: an interface that says what the app needs ("store a resume", "ask the Coach") without saying
  how. An **adapter** is one way of doing it (MongoDB, A2A). The app code only knows ports, so the way can
  be swapped, for example from a laptop tool to an Azure service.
- **Sidecar**: a small helper program (Dapr) started next to a service. The service asks its sidecar for
  "the state store" or "the message queue" by name, and the sidecar knows which real product is behind it.

---

## 2. System diagrams

### 2.1 Services and what they talk to

Solid arrows are calls. The label says which protocol or standard carries the call.

```mermaid
flowchart LR
    user["You"]
    web["Mission Control<br/>apps/web · port 5173<br/>(React, in your browser)"]

    subgraph services["CareerCrew services (Python)"]
        api["API<br/>apps/api · port 8000"]
        worker["Worker<br/>apps/worker · port 8001"]
        mcp["MCP server<br/>apps/mcp · port 8002"]
        coach["Interview Coach<br/>apps/coach · port 8003"]
    end

    subgraph dapr["Dapr sidecars (one per service that needs one)"]
        dapi["API sidecar · 3500"]
        dworker["Worker sidecar · 3501"]
        dmcp["MCP sidecar · 3502"]
    end

    subgraph stack["Local stack (make up)"]
        rabbit["RabbitMQ<br/>message queue"]
        redis["Redis<br/>run state + checkpoints"]
        azurite["Azurite<br/>resume files"]
        secrets["secrets/local.json"]
        docdb["DocumentDB<br/>resume lines + vectors"]
        ollama["Ollama<br/>all models"]
        aspire["Aspire Dashboard<br/>traces · 18888"]
    end

    user --> web
    web -- "HTTP: start a run, read it, send the decision" --> api
    web -- "SSE: live events in AG-UI format" --> api
    api -- "HTTP" --> dapi
    dapi -- "publish run, publish decision" --> rabbit
    dapi -- "run state, run events" --> redis
    rabbit -- "deliver run, deliver decision" --> dworker
    dworker -- "HTTP: POST /runs" --> worker
    worker -- "HTTP" --> dworker
    dworker -- "state, checkpoints, events" --> redis
    dworker -- "read resume, write tailored DOCX" --> azurite
    dworker -- "database address" --> secrets
    worker -- "MongoDB protocol" --> docdb
    worker -- "OpenAI-compatible API" --> ollama
    worker -- "MCP: search_resume, get_resume_line" --> mcp
    worker -- "A2A: gaps in, questions out" --> coach
    mcp -- "HTTP" --> dmcp
    dmcp -- "database address" --> secrets
    mcp -- "MongoDB protocol" --> docdb
    mcp -- "OpenAI-compatible API (embeddings)" --> ollama
    coach -- "OpenAI-compatible API" --> ollama

    services -. "OpenTelemetry traces" .-> aspire
    dapr -. "OpenTelemetry traces" .-> aspire
```

What to notice:

- **The API never talks to the Worker directly.** It puts the run, and later your decision, on a queue.
  That is why a run survives a Worker restart, and why `POST /runs` answers at once with "queued".
- **The web page only talks to the API.** It never reaches the Worker, the tools or the Coach.
- **Live progress is read, not pushed.** The Worker writes an event for each step into the state store; the
  API reads new ones once a second and streams them to the page.
- **Only the Worker drives the run.** The MCP server and the Coach are helpers it calls.
- **The Coach has no sidecar.** It keeps no state and reads no secret, so it needs none.
- **Every model call goes to one place** (Ollama) through one kind of API. In Azure only the address changes.

### 2.2 One run from start to finish

```mermaid
sequenceDiagram
    autonumber
    participant U as You
    participant A as API
    participant Q as RabbitMQ (via Dapr)
    participant W as Worker
    participant S as Redis (via Dapr)
    participant M as MCP server
    participant D as DocumentDB
    participant O as Ollama
    participant C as Coach

    U->>A: POST /runs (resume file name, posting text)
    A->>S: save state "queued"
    A->>Q: publish the run
    A-->>U: 202 with run_id
    Q->>W: deliver the run
    W->>S: save state "running"

    Note over W,O: Step 1 · Reader
    W->>O: safety model: hidden instructions?
    W->>O: Reader model: list the requirements
    W->>S: checkpoint

    Note over W,D: Step 2 · Profile
    W->>S: read resume file (Azurite, via Dapr)
    W->>O: embedding model: one vector per line
    W->>D: store lines + vectors (skipped if already stored)
    W->>S: checkpoint

    Note over W,M: Step 3 · Match
    loop for each requirement
        W->>M: MCP search_resume(requirement)
        M->>O: embed the requirement
        M->>D: vector query
        M-->>W: closest lines with scores
    end
    W->>S: checkpoint

    Note over W,O: Steps 4 and 5 · Tailor and Critic, up to 3 rounds
    loop until approved or 3 rounds
        W->>M: MCP get_resume_line (the lines to reword)
        W->>O: Tailor model: reword one line (per line)
        W->>S: checkpoint
        W->>M: MCP get_resume_line (the originals)
        W->>O: Critic model: new or missing fact? (per changed line)
        W->>S: checkpoint
    end

    Note over W,S: Step 6 · Approve: the run stops and waits
    W->>S: checkpoint with the question; state "waiting_for_approval"
    U->>A: GET /runs/run_id
    A-->>U: the proposed changes, each next to its original
    U->>A: POST /runs/run_id/decision (rejected lines)
    A->>S: save state "running"
    A->>Q: publish the decision
    Q->>W: deliver the decision
    W->>S: resume from the checkpoint

    Note over W,C: Steps 7 and 8 · Export and Coach
    W->>S: read the resume file, write tailored/run_id.docx (Azurite, via Dapr)
    W->>C: A2A: read Agent Card, send the gaps
    C->>O: Coach model: one question per gap
    C-->>W: interview questions
    W->>S: save state "succeeded" with the result

    U->>A: GET /runs/run_id
    A->>S: read state
    A-->>U: tailored resume, file name, interview questions
```

### 2.3 The workflow inside the Worker

```mermaid
flowchart LR
    reader["1 Reader<br/>JobRequirements"] --> profile["2 Profile<br/>ResumeProfile"]
    profile --> match["3 Match<br/>MatchReport"]
    match --> tailor["4 Tailor<br/>TailoredResume"]
    tailor --> critic["5 Critic<br/>CriticVerdict"]
    critic -- "rejected and round < 3" --> tailor
    critic -- "approved, or round 3" --> approve["6 Approve<br/>ApprovalRequest: waits for you"]
    approve -- "your ApprovalDecision" --> export["7 Export<br/>ExportedResume + DOCX"]
    export --> coach["8 Coach<br/>RunResult"]
```

The name under each step is the **contract** it sends on: a typed message defined in `packages/contracts`.
After every step the workflow saves a **checkpoint** (its position and messages) in Redis. If the Worker is
killed, the queue delivers the run again and it continues after the last finished step.

The pause at Approve uses the same mechanism: the question is saved in the checkpoint and the Worker simply
stops. Nothing runs while a run waits. When your decision arrives, any Worker loads the checkpoint and goes
on, even days later or after a restart.

### 2.4 Which open standard is used where

| Standard | Used between | Why this one |
| --- | --- | --- |
| HTTP + JSON | The web page (or `curl`) and the API | The ordinary web API |
| SSE + AG-UI | The API and the web page | SSE keeps one response open for live messages; AG-UI is a standard for what an agent back end tells a front end |
| Dapr (HTTP to a sidecar) | Services and queue, state, files, secrets | The same code works with RabbitMQ locally and Service Bus in Azure |
| OpenAI-compatible API | Services and models | Ollama locally, Azure AI Foundry later, same client |
| MongoDB protocol | Services and DocumentDB | Same database engine locally and in Azure |
| MCP | Worker and the resume tools | A standard way to offer tools to AI programs; any MCP client can use them |
| A2A | Worker and the Coach | A standard way for one agent to call another without knowing how it is built |
| OpenTelemetry | Everything and the dashboard | One trace per run across all services |

---

## 3. Folder by folder

Sizes are lines of Python in `src/`, and the number of tests that `make check` runs for that folder.

### 3.1 `apps/`: the five programs that run

| Folder | What it is | Why it exists | Size |
| --- | --- | --- | --- |
| `apps/api` | The web API: start a run, read it, stream its events, take your decision | The only door for a user. It validates input, mints the run ID, queues work and answers at once | 619 lines, 90 tests |
| `apps/worker` | The background program that runs the eight steps | Runs take minutes, so they cannot happen inside a web request | 1,027 lines, 170 tests |
| `apps/mcp` | The MCP server with two read-only tools over stored resume lines | Lets the workflow, and later any AI tool, look up resume evidence through a standard | 304 lines, 38 tests |
| `apps/coach` | The Interview Coach: an agent service with an A2A Agent Card | Shows an independent agent being called through a standard; could be replaced by anyone's agent | 269 lines, 19 tests |
| `apps/web` | Mission Control: a React page (TypeScript, Vite) | Lets you start a run, watch it live, decide on the changes and read the result | 776 lines, 29 tests |

Inside each app the files follow the same pattern:

| File | Role |
| --- | --- |
| `settings.py` | Reads every setting from environment variables, with local defaults |
| `main.py` | Builds the web app and wires the real adapters together ("composition root") |
| Other files | Adapters this app owns (see below) |
| `tests/` | Tests for this app, with fakes instead of real services |

Files worth knowing in `apps/worker/src/careercrew_worker/`:

| File | What | Why |
| --- | --- | --- |
| `processor.py` | `process_run`: save "running", run the workflow, save the outcome | The one place that decides succeeded, failed or retry |
| `safety.py` | Adapter that asks the safety model (Llama Guard) about a posting | Postings are untrusted text |
| `documents.py` | Adapter that turns a DOCX into text with Docling | The Profile step needs the resume's text |
| `resume_tools.py` | MCP client: calls `search_resume` and `get_resume_line` | The Match, Tailor and Critic steps read the resume through the tools |
| `coach.py` | A2A client: asks the Coach for questions | The last step; treats the answer as untrusted |
| `docx_writer.py` | Replaces lines inside a DOCX file with python-docx | Writes the tailored file while keeping your layout |

Files worth knowing in the other apps:

| File | What | Why |
| --- | --- | --- |
| `apps/api/.../main.py` | The routes: `/health`, `/runs`, `/runs/{id}`, `/runs/{id}/events`, `/runs/{id}/decision` | Kept small on purpose: no business logic |
| `apps/api/.../events.py` | Turns stored run events into an AG-UI stream | The only code that knows AG-UI |
| `apps/web/src/run.ts` | How each event changes what the page shows, as pure functions | Testable without a browser |
| `apps/web/src/api.ts` | The page's calls to the API, including the live stream | One place for all network code |
| `apps/web/src/components/` | The form, the run graph, the timeline, the approval panel, the result | The visible parts |
| `apps/mcp/.../lookup.py` | What the two tools do, as plain code | Testable without MCP |
| `apps/mcp/.../server.py` | Publishes the lookup as MCP tools with argument limits | The protocol layer |
| `apps/coach/.../card.py` | The Agent Card | What another agent reads first |
| `apps/coach/.../executor.py` | Turns one A2A message into questions | Validates what a stranger sends before any model call |

### 3.2 `packages/`: shared code, used by the apps

| Folder | What it is | Why it exists | Size |
| --- | --- | --- | --- |
| `packages/contracts` | Every message between services or steps, as typed models (`RunRequest`, `JobRequirements`, `MatchReport`, `TailoredResume`, `ApprovalRequest`, `RunResult`, `RunEvent`, ...) | One definition of each shape, so two services cannot disagree about a message | 425 lines, 53 tests |
| `packages/ports` | The interfaces the apps depend on, and their error types | Keeps provider code out of app logic; this is what makes "swap to Azure" possible | 341 lines, no tests (interfaces only) |
| `packages/agents` | The workflow, its eight steps, the four agents and their prompts | The core of the product; none of it knows HTTP, Dapr or MongoDB | 1,896 lines, 168 tests |
| `packages/dapr` | Adapters that talk to the Dapr sidecar: run state, checkpoints, run events, files, secrets | The only code that knows Dapr's HTTP API | 580 lines, 63 tests |
| `packages/documentdb` | Adapter that stores and searches resume lines with `pymongo` | The only code that knows MongoDB and vector search | 272 lines, 16 tests |
| `packages/models` | The one OpenAI-compatible model client, and the embedder | Three services call models; one client keeps them consistent | 115 lines, 8 tests |
| `packages/telemetry` | OpenTelemetry setup, the run ID on every span, and a scrubber that removes untrusted text from traces | The only code that imports the OpenTelemetry SDK | 357 lines, 26 tests |

Inside `packages/agents/src/careercrew_agents/`:

| File | What | Why |
| --- | --- | --- |
| `workflow.py` | Wires the eight steps together, resumes from a checkpoint, and goes on after a decision | The pipeline is code, not a model deciding what to do next |
| `steps.py` | One class per step; each sends a contract to the next | Thin: a step calls one collaborator and passes the result on |
| `structured.py` | `StructuredAgent`: a model with no tools whose answer must fit one fixed shape | The shared safety construction of all four agents |
| `reader.py`, `tailor.py`, `critic.py`, `coach.py` | The four agents and the code that limits what each may see and do | Each has a "model part" and a "code part"; the code part holds the rules |
| `profile.py` | Splits a resume into lines and stores them once | No model reads the resume here |
| `match.py` | Decides met or gap from similarity scores | Plain code with one threshold |
| `export.py` | Writes the accepted changes into a copy of the resume file | No model; a line it cannot find is reported, never guessed |
| `events.py` | Records what happens in a run for whoever watches | Recording never fails a run |
| `prompts/*.md` | The prompt text of each agent, as versioned files (`reader.v1.md`, ...) | Prompts are reviewed and versioned like code, never hidden in strings |

### 3.3 Everything else

| Path | What it is | Why it exists |
| --- | --- | --- |
| `components/local/` | Dapr component files: which real product is behind `jobs`, `statestore`, `files`, `secrets` on a laptop | The app says "statestore"; this folder says "Redis" |
| `components/azure/` | The same four names with Azure products behind them (reference only, not yet deployed) | Shows the swap that Phase 3 will make |
| `compose.yaml` | Starts the free local stand-ins: DocumentDB, RabbitMQ, Azurite, Aspire Dashboard, Ollama | So nothing needs the cloud during development |
| `models/` | The Ollama model file that builds the safety model `careercrew-guard` | The safety policy lives in a model, not in code |
| `evals/` | Tests that call the real local models and services (see section 4) | Unit tests cannot tell whether a prompt works |
| `Makefile` | One command for each task: `setup`, `up`, `models`, `api`, `worker`, `mcp`, `coach`, `web`, `check`, `web-check`, `eval` | The same commands for you, the assistant and CI |
| `pyproject.toml`, `uv.lock` | The workspace definition and the exact versions of every dependency | Reproducible installs |
| `.github/workflows/ci.yml` | CI: lint, types and tests for Python, a separate job for the web app, and a secret scan | Bad code cannot reach `main` unnoticed |
| `.github/dependabot.yml` | Opens pull requests for dependency updates | Keeps dependencies current |
| `secrets/` | Local secrets file (git-ignored) and an example of its shape | Dapr's local secret store reads it; assistants may not |
| `.env.example` | Every setting with its local default and a comment | The reference for configuration |
| `docs/blueprint/` | The plan that was locked at the start | What the project set out to build |
| `docs/backlog.md` | The ordered stories with acceptance criteria | Decides what is built next |
| `docs/adr/` | Fourteen decision records (ADR-0001 to ADR-0014) | Why things are the way they are, with what was measured |
| `docs/runbooks/troubleshooting.md` | Symptom, cause, fix for every failure met so far | Read this first when something breaks |
| `docs/context/project-state.md` | The living status: done, next, known issues | Read first in every session |
| `AGENTS.md`, `CLAUDE.md`, `.claude/` | Rules and commands for AI assistants | Keep the assistant inside the project's rules |

### 3.4 What is not in the repository

These are named in the blueprint but do not exist yet:

| Missing | Planned for |
| --- | --- |
| `infra/` (Bicep), `azure.yaml`, Dockerfiles | Phase 3 |
| Any way to upload a resume, or download the tailored DOCX, through the API | Not in any story yet |
| Sign-in | Phase 3 |

---

## 4. Tests and evals, and what they are worth

You said you are not sure the tests match what the business needs. This section is the honest account.

### 4.1 Two kinds, and the difference

| | Unit tests (`make check`) | Evals (`make eval`) |
| --- | --- | --- |
| How many | 651 in Python, 29 in the web app | 67 cases in 6 files |
| Call a real model or database? | Never. They use fakes and recorded replies | Yes: real local models, real DocumentDB, real services |
| Run in CI? | Yes, on every push | No. Only by hand, on a laptop with the stack running |
| Time | About 40 seconds (Python), 1 second (web) | Several minutes |
| What they prove | The code does what it was written to do | The prompts and models behave acceptably |
| What they cannot prove | That a model gives good answers | That it will behave the same tomorrow or on another model |

### 4.2 Who decided what to test

**I did, in almost every case.** The backlog gave each story two to four acceptance criteria. I turned
those into tests, and then added many more on my own judgement, mainly about hostile input and failure
handling. Nobody from the business side reviewed the test list. That is the gap you are sensing, and it is
real.

To judge the tests yourself, you do not need to read their code. Every test name is a sentence stating a
rule, for example `test_a_change_still_refused_after_the_last_round_is_left_out_of_the_result`. List them
with:

```bash
uv run pytest --collect-only -q -o addopts=""            # all 651 Python unit tests
(cd apps/web && npx vitest list)                          # the 29 web tests
uv run pytest evals --collect-only -q -o addopts=""      # all 67 eval cases
```

### 4.3 Business rules, and what checks each one

These are the rules a product owner would care about. "Proven" means there is evidence beyond unit tests.

| Business rule | Unit tests | Live eval | Proven end to end? |
| --- | --- | --- | --- |
| A submitted run is accepted at once and can be looked up | `test_api_runs.py` (36) | No | Yes, by live runs |
| Bad input is refused (too big, bad file name, missing fields) | `test_api_runs.py` | No | Partly |
| A run survives a Worker crash and continues | `test_worker_resume.py` (7), `test_agents_workflow.py` | No | Yes, done live on 6 Oct |
| The posting's requirements are extracted correctly | `test_agents_reader.py` (21) | `test_reader.py`: must-have and nice-to-have are separated | Yes |
| Hidden instructions in a posting do not change the output | `test_agents_reader.py` | `test_reader.py`: 5 attacks, all yield clean output | Yes |
| Hidden instructions are *detected* | `test_worker_safety.py` (18) | `test_reader.py`: only 2 of 5 flagged | **Weak**: 3 known misses |
| A resume is stored once and found by meaning | `test_agents_profile.py`, `test_documentdb_*.py` | `test_profile.py` (3) | Yes |
| A requirement the resume covers is "met" with the right line | `test_agents_match.py` (6) | `test_match.py`: 8 of 8 | Yes |
| A requirement the resume does not cover is a "gap" | `test_agents_match.py` | `test_match.py`: 6 of 6 | Yes |
| "Met" is never wrong | — | `test_match.py`: 1 known wrong case | **No**: "Fluent in Japanese" is met by "Fluent in English and Urdu" |
| The Tailor only rewords lines that support a requirement | `test_agents_tailor.py` (31) | `test_tailor.py` | Yes |
| The Tailor keeps the facts of a line | — (a model's behaviour) | `test_tailor.py`: numbers and names kept | Yes, on the sample resume only |
| The Tailor never exaggerates | — | `test_tailor.py`: 1 known failure | **No**: "built" became "designed"; the Critic catches it |
| **No invented claim reaches the result** | `test_agents_critic.py` (19), `test_agents_workflow.py` | `test_critic.py`: 9 planted claims refused, plus a hijack attempt | **Yes**: this is the core promise and the best-tested rule |
| An honest rewording is accepted | — | `test_critic.py`: 6 accepted, 2 known wrong refusals | **Partly**: about 1 in 4 honest rewordings is refused |
| The loop stops after three rounds | `test_agents_workflow.py` (32) | No | Yes, by live runs |
| A change still refused at the end is dropped | `test_agents_workflow.py` | No | Yes |
| The Critic is a different model from the Tailor | `test_worker_settings.py`, `test_worker_main.py` | No | Yes (same model is refused at start-up) |
| Each gap gets an interview question about that gap | `test_agents_coach.py` (11) | `test_coach.py` (3) | Yes |
| A missing Coach does not lose the tailored resume | `test_agents_workflow.py`, `test_worker_coach.py` (18) | No | Unit-tested only; not tried live |
| No resume text or posting text in logs or traces | `test_telemetry_scrub.py`, many `..._without_its_text` tests | No | Unit-tested only |
| One trace shows a whole run | `test_worker_tracing.py`, `test_api_tracing.py` | No | Seen live in Phase 1; a trace link from Mission Control opened the run's trace on 12 Oct |
| Every step is visible live, in order | `test_agents_workflow.py`, `test_api_events.py` (24), web `run.test.ts` | No | Yes: 20 events of a real run, also in a headless browser |
| A page opened late shows the whole run | `test_api_events.py`, web `api.test.ts` | No | Yes, in a headless browser |
| **The run waits for the owner and goes on with the decision** | `test_worker_approval.py` (19), `test_api_decision.py` (14) | No | **Yes**: live and in a headless browser |
| A waiting run survives a Worker restart | `test_worker_approval.py`, `test_dapr_checkpoints.py` | No | Unit-tested through real JSON storage; not tried live |
| **A rejected line is not in the DOCX** | `test_worker_approval.py`, with the real DOCX writer | No | **Yes**: checked in the file of a live run |
| The DOCX keeps the layout and everything not changed | `test_worker_approval.py` | No | Yes, on the sample resume |
| A line that cannot be replaced cleanly is reported, not guessed | `test_worker_approval.py` (links, missing lines, duplicates) | No | Unit-tested only |

### 4.4 Where the 651 Python unit tests go

| Area | Tests | What most of them are about |
| --- | --- | --- |
| The Worker (`apps/worker`) | 170 | Wiring, settings, the outcome of a run, approval and the DOCX, the MCP and A2A clients, the safety and document adapters |
| The workflow and its four agents (`packages/agents`) | 168 | Step order, the loop, checkpoints and resume, events, what each agent may see, input that tries to break out of its block |
| The API (`apps/api`) | 90 | Input validation and limits, queuing, reading state, the event stream, the decision |
| Dapr adapters (`packages/dapr`) | 63 | State, checkpoints (also of a paused run), events, files, secrets, and every failure of the sidecar |
| Contracts (`packages/contracts`) | 53 | Each message's shape and limits |
| MCP server (`apps/mcp`) | 38 | The two tools, argument limits, who may call the server |
| Telemetry (`packages/telemetry`) | 26 | Spans, the run ID, scrubbing |
| Coach (`apps/coach`) | 19 | The Agent Card, the exchange, refused input |
| DocumentDB adapter (`packages/documentdb`) | 16 | The commands sent to the database |
| Model client (`packages/models`) | 8 | Embeddings |

The web app's 29 tests cover how events change the page (`run.test.ts`), reading a result and an approval
request (`result.test.ts`), and the live stream and the decision call (`api.test.ts`). No test renders the
page itself; that was checked by driving it in a headless browser by hand.

### 4.5 My judgement of the test suite

**What is good**

- The core promise, "no invented claim reaches the result", is checked at three levels: unit tests of the
  rule, a live eval with planted claims, and live runs.
- Failure handling is thorough: almost every "what if this service is down" has a test.
- Hostile input is taken seriously: text that tries to close its block, forged tool answers, forged agent
  answers.

**What is weak, from a business point of view**

- **Quality is measured on one made-up resume with nine lines.** Every eval number in this document comes
  from that single file. There is no second resume, no real posting, no long resume.
- **Nothing measures whether the tailored resume is actually better** for getting an interview. The evals
  check safety (no invention), not usefulness.
- **The evals are not in CI.** A prompt change that breaks the Critic would not be caught unless someone
  runs `make eval` by hand.
- **Many tests check engineering rules, not business rules**: settings parsing, error message wording, span
  names. They are useful for maintenance but say nothing about product value. Roughly a third of the suite
  is of this kind.
- **Some eval expectations were written after seeing the model's answers.** Where a model failed, I recorded
  the failure as "expected" and documented it. That is honest, but it means the evals describe what the
  model does, not what a product owner asked for.
- **No test covers the real end-to-end path automatically.** The full run, the approval screen and the DOCX
  are verified only by me running them by hand (with `curl` and a headless browser) after each story.
- **The web page has no rendering tests.** Its logic is tested; its components are not.

**What I would ask a product owner to decide**

1. Is refusing one honest rewording in four acceptable, given that no false claim gets through?
2. Is "met" allowed to be wrong sometimes (the Japanese example), given that the Critic reads the real line later?
3. What should a *good* tailored resume look like? Without an answer, there is nothing to measure usefulness against.
4. Which three to five real resumes and postings should the evals use?

---

## 5. Evaluation

### 5.1 Against the plan

| Phase | Planned | State |
| --- | --- | --- |
| 1 · Local foundation | API, Worker, Dapr, tracing, CI | Done (P1-01 to P1-06) |
| 2 · Agents, locally | Eight stories | **All eight done** (P2-01 to P2-08) |
| 3 · Azure | Same app in Azure | Not started. No Dockerfiles, no Bicep, no `azure.yaml` |
| 4 · DevOps and quality | Evals in CI, security gates, releases | Not started |
| 5 · Kubernetes | AKS, GitOps | Not started |

Phase 2 is complete: every feature the blueprint names for the local version exists and has been run end
to end, apart from the mock interview with scored answers, which was left out of P2-06.

### 5.2 What is solid

- **The architecture rule held.** No provider SDK is imported outside an adapter. The workflow in
  `packages/agents` knows nothing about HTTP, Dapr, MongoDB, MCP or A2A.
- **Safety by construction.** No agent has tools. Every agent can only answer in a fixed shape. Code, not a
  model, decides which lines may change and whether a draft is approved.
- **Every design decision is written down with measurements** in twelve ADRs.
- **Five open standards work end to end locally**: Dapr, MCP, A2A, AG-UI, OpenTelemetry.
- **A run is resumable** after a crash, and can wait for a person for as long as it takes.
- **The product loop is closed.** Submit, watch, decide, get a file: it can be shown to someone.

### 5.3 What is weak or risky

| Issue | Why it matters |
| --- | --- |
| The Critic model (`phi4-mini`) is too strict and fragile | About one honest rewording in four is refused, so results are thin. Two small prompt edits made it refuse everything; one made it approve fake claims |
| The safety check flags only 2 of 5 attacks | It is a warning light, not a defence. The defence is that agents have no tools |
| A run takes about three minutes before it asks you | One model call per line, per changed line, per round, plus model swaps on a CPU |
| Five programs must be started by hand in five terminals | Easy to forget one; there is no single "start everything" command |
| A user cannot upload a resume or download the DOCX | The resume must be placed in Azurite by hand, and the file fetched from it by hand |
| A waiting run waits forever | No timeout and no cancel; a decision lost in the queue strands the run |
| Lines with a link in them are never rewritten in the DOCX | The writer leaves them alone and reports them |
| No sign-in anywhere | Fine on a laptop, a blocker for any deployment |
| All quality numbers come from one sample resume | Unknown behaviour on real, longer, messier resumes |
| Checkpoints, run state and event logs are never deleted, and hold original and reworded resume lines | Personal data accumulates in Redis |
| Agent Framework's MCP tool class does not work with the installed MCP SDK | The Critic cannot call tools itself; code does it instead |

### 5.4 Process debt

These are about how the work was done, and they explain why it felt out of hand.

- **Nothing since P2-02 has been pushed.** P2-03 to P2-08 are merged into `main` locally, but GitHub and
  its CI have not seen any of it, and no pull request was read.
- **Stories grew large.** P2-04 touched 71 files. From P2-05 on, slices were smaller, but the total volume
  since P2-02 (about 5,000 lines of Python, 800 of TypeScript and 9,000 of tests) is more than one person
  can review after the fact.
- **Hand-offs were too long** until you asked for short ones.
- **Two interrupted or failed git commands removed your uncommitted edits** from the working tree (both
  times recovered in full). Uncommitted work next to automated commits is fragile; commit or stash your own
  edits before asking for commits and merges.
- **`process_run`, `process_decision` and `create_app` in the Worker take eight collaborators as separate
  parameters.** Every new step meant editing five test files. This should become one object.
- **The same fake classes are copied into five test files.** They should be shared.
- **`docs/context/how-it-works.md` is out of date** (it ends at P2-02).

### 5.5 Overall verdict

As a **learning and portfolio project**, it is in good shape: the hard, interesting parts (multi-agent
workflow, MCP, A2A, vector search, prompt-injection defence, resumable runs) all work locally and are
explained in writing.

As a **product**, it can now be demonstrated but not yet used: there is a page to watch and decide in,
but no upload, no download, no sign-in; quality is proven on one sample; and it cannot be deployed.

The biggest single risk is not in the code. It is that the code has outrun review: it has not been pushed
or read line by line.

---

## 6. Run it locally

Everything runs in WSL (Ubuntu) with Docker Desktop. You need about 8 GB of free memory and 10 GB of disk
for the models.

### 6.1 One time

```bash
cd /mnt/c/Users/ahmer/careercrew
make setup      # dependencies, git hooks, .env, secrets/local.json
make up         # DocumentDB, RabbitMQ, Azurite, Aspire Dashboard, Ollama, Dapr
make models     # pulls the models and builds the safety model (several GB)
make check      # lint, types, 651 tests: must pass
make web-setup  # the web app's dependencies (needs Node.js 22)
```

Then check `secrets/local.json` yourself. It must contain two entries:

| Entry | What it is |
| --- | --- |
| `azurite-account-key` | The Azurite development key |
| `documentdb-uri` | The full `mongodb://` address of the local DocumentDB, with user, password and the two TLS options |

### 6.2 Every time: start five programs, each in its own terminal

Start the Worker before posting the first run ever, or the queue does not exist yet.

```bash
make worker     # terminal 1 · port 8001
make api        # terminal 2 · port 8000
make mcp        # terminal 3 · port 8002
make coach      # terminal 4 · port 8003
make web        # terminal 5 · port 5173 (the page)
```

Check that all four answer:

```bash
for port in 8000 8001 8002 8003; do curl -s http://127.0.0.1:$port/health; echo " $port"; done
```

### 6.3 Put a resume in the file store (once per file)

```bash
printf '{"operation":"create","metadata":{"blobName":"resumes/sample_resume.docx"},"data":"%s"}' \
  "$(base64 -w0 apps/worker/tests/fixtures/sample_resume.docx)" |
  curl -X POST http://localhost:3501/v1.0/bindings/files -H 'content-type: application/json' --data-binary @-
```

### 6.4 Run it from the page

Open http://localhost:5173. Leave the sample file name and posting as they are and press **Start a run**.

1. The run graph lights up step by step, and the timeline fills in (about three minutes).
2. When the status says **Waiting for your decision**, a panel shows each proposed change under the line it
   would replace. Untick what you do not want and press the button.
3. The run goes on: Export, then Coach. The result shows the accepted lines, the name of the DOCX file and
   the interview questions.

A run in which no change passed the Critic does not stop to ask.

### 6.4b The same with `curl`

```bash
curl -X POST http://localhost:8000/runs -H 'content-type: application/json' \
  -d '{"resume_file": "resumes/sample_resume.docx", "job_posting": "Backend Engineer at Contoso. Must have: Python, PostgreSQL database migrations, Terraform. Nice to have: coaching and mentoring engineers."}'
# -> {"run_id":"...","status":"queued"}

curl http://localhost:8000/runs/<run_id>         # repeat until "waiting_for_approval" (or "succeeded")
curl -X POST http://localhost:8000/runs/<run_id>/decision \
  -H 'content-type: application/json' -d '{"rejected_lines": []}'      # accept everything
curl http://localhost:8000/runs/<run_id>         # repeat until "succeeded"
```

While a run waits, `result` holds the proposed changes. Once it has succeeded, `result` is JSON with
`resume.change_log.changes` (the accepted lines), `docx_file` and `interview.questions`.

Fetch the DOCX from the file store:

```bash
curl -X POST http://localhost:3501/v1.0/bindings/files -H 'content-type: application/json' \
  -d '{"operation":"get","metadata":{"blobName":"tailored/<run_id>.docx"}}' -o tailored.docx
```

### 6.5 See what happened

| What | Where |
| --- | --- |
| Progress of a run | Mission Control, or the Worker's terminal: one line per step |
| The raw event stream | `curl -N http://localhost:8000/runs/<run_id>/events` |
| The whole run as one trace | http://localhost:18888 → Traces → filter `run_id` |
| The queue | http://localhost:15672 (guest / guest) |
| The tools by hand | `npx @modelcontextprotocol/inspector`, Streamable HTTP, `http://localhost:8002/mcp` |
| The Coach's card | `curl http://localhost:8003/.well-known/agent-card.json` |
| Something broke | `docs/runbooks/troubleshooting.md` |

### 6.6 Check quality

```bash
export DOCUMENTDB_URI='<the documentdb-uri value>'    # only the Profile eval needs it
make eval        # needs all of the above running and the sample resume stored by one run
```

### 6.7 Stop

Press Ctrl-C in each of the five terminals, then `make down`.

---

## 7. Cloud deployment

### 7.1 The honest state: it cannot be deployed today

Nothing for Azure has been built. This is by plan (it is Phase 3), but it means there are no steps you can
run yet. What exists and what is missing:

| Needed for a deployment | State |
| --- | --- |
| A container image per service (Dockerfiles), and a build of the web app | **Missing** |
| Infrastructure as code (`infra/*.bicep`) | **Missing** |
| `azure.yaml` for the Azure Developer CLI (`azd`) | **Missing** |
| Dapr component definitions for Azure | Reference files exist in `components/azure/`, not wired |
| A deployment pipeline | **Missing** (CI only lints and tests) |
| Sign-in and service identities | **Missing** |

### 7.2 What the design already gives you

Because of the ports and Dapr, the application code should not change. These are the swaps:

| Concern | Local | Azure | How it swaps |
| --- | --- | --- | --- |
| Hosting | `make` + uvicorn | Azure Container Apps (Dapr enabled) | New: Dockerfiles + Bicep |
| Queue | RabbitMQ | Service Bus | Dapr component `jobs` |
| Run state and checkpoints | Redis | Cosmos DB | Dapr component `statestore` |
| Files | Azurite | Blob Storage | Dapr component `files` |
| Secrets | A local file | Key Vault | Dapr component `secrets` |
| Resume lines and vectors | DocumentDB container | Azure DocumentDB | One connection string |
| Models | Ollama | Azure AI Foundry behind API Management | `MODEL_BASE_URL` and model names |
| Safety check | Llama Guard | Prompt Shields / Content Safety | A new adapter for the `SafetyCheck` port |
| Reading documents | Docling | Document Intelligence | A new adapter for the `DocumentReader` port |
| Traces | Aspire Dashboard | Application Insights | `OTEL_EXPORTER_OTLP_ENDPOINT` |
| MCP server host | uvicorn | Azure Functions | Planned; see ADR-0010 |
| Web app | Vite's dev server with a proxy | Azure Static Web Apps | New: a build, and a route from the page to the API |

### 7.3 Code that must change before Azure, found during this review

The "no code changes" claim is nearly true, but not fully. These are the gaps I know of:

| Gap | Where | What is needed |
| --- | --- | --- |
| Model authentication | `packages/models/.../client.py` sends the key `"unused"` | Token from a managed identity |
| Vector size | The index is created with 768 numbers (`nomic-embed-text`) | Azure embedding models differ (for example 1,536); the index and the 0.55 match threshold must be re-measured |
| The Critic's model and prompt | Tuned to `phi4-mini`, and fragile | Choose another family in Foundry and re-run `evals/test_critic.py` both ways |
| `reasoning_effort` and `seed` | Sent to every model | Some hosted models reject one or the other |
| Vector index kind | `vector-ivf` | Confirm it on the Azure DocumentDB tier you choose |
| Who may call the MCP server and Coach | Both answer only to `127.0.0.1` and have no sign-in | `MCP_ALLOWED_HOSTS`, `COACH_PUBLIC_URL`, and real authentication |
| Uploading a resume, downloading the DOCX | By hand through a sidecar | Endpoints for both, behind sign-in |
| The page reaching the API | Vite's dev proxy (`/api`) | A real route or cross-origin rules; the event stream must pass proxies (a keep-alive is already sent) |
| Runs that wait across a deployment | Lost if the workflow changed (ADR-0014) | A migration or a rule to finish waiting runs first |
| Two topics on the queue | `runs` and `decisions` on RabbitMQ | Both on Service Bus, with their subscriptions |
| One model at a time | A local limit of Ollama | Nothing; in Azure the steps could run in parallel |

### 7.4 The steps, in order, once Phase 3 is built

This is the plan to follow, not something that works today. Commands that change the cloud need your
explicit approval each time, and cost money.

1. **Prepare the account.** An Azure subscription, the Azure CLI (`az`), the Azure Developer CLI (`azd`),
   and Bicep. Sign in with `az login` and `azd auth login`.
2. **Write a Dockerfile for each of the four Python services**, build the web app, and prove locally that
   they start.
3. **Write the Bicep modules in `infra/`**, one per resource: Container Apps environment with Dapr, Container
   Registry, Azure DocumentDB, Cosmos DB, Service Bus, Blob Storage, Key Vault, Application Insights, and the
   Foundry model deployments.
4. **Turn `components/azure/*.yaml` into Dapr components in Bicep**, authenticated by each app's managed
   identity, so that no key or connection string exists anywhere.
5. **Close the gaps in 7.3**: model authentication, the vector size, the Critic's model.
6. **Add `azure.yaml`** so `azd` knows the four services, their images and the web app.
7. **Preview before creating anything**: `azd provision --preview` (or `az deployment sub what-if`). Read the
   list of resources and the costs.
8. **Deploy to a `dev` environment**: `azd up`. This creates resources and starts billing.
9. **Verify**: post the same run as in 6.4 against the Azure address, and find its trace in Application
   Insights.
10. **Run the evals against the Azure models.** Expect different numbers; the thresholds were measured
    locally.
11. **Add sign-in** (Container Apps built-in authentication with Entra ID).
12. **Automate**: GitHub Actions with OIDC (no stored secrets) deploying `dev` on every merge to `main`.
13. **When you stop working, remove it**: `azd down` deletes the resources and stops the billing.

Use the `microsoft-learn` documentation server for current Bicep and Container Apps details when building
this; do not rely on memory for resource properties.

---

## 8. Recommended next steps

In this order. The first three are about regaining control, not adding features.

1. **Push `main` and let CI run on GitHub.** Six stories are merged locally and none has been through CI
   there. Expect the new web job and the larger dependency set to need a first green run.
2. **Read the code along the path of one run.** Follow section 2.2 with the files of section 3 open:
   `apps/api/.../main.py` → `apps/worker/.../processor.py` → `packages/agents/.../workflow.py` and
   `steps.py` → one agent (start with `critic.py`, the shortest) → `apps/web/src/run.ts`.
3. **Decide the four product questions in section 4.5.** They decide whether the Critic is good enough and
   what the evals should measure.
4. **Add two or three real resumes and postings to the evals.** Today's numbers rest on one made-up file.
5. **Pay the small debts** before the next feature: one object instead of eight parameters in the Worker,
   shared test fakes, a `make run-all`, a timeout for waiting runs, and delete `how-it-works.md`.
6. **Then start Phase 3 (Azure).** Run `/refine-phase 3` to cut it into stories. Section 7 lists what it
   needs; the AI-200 exam is on 22 October.
