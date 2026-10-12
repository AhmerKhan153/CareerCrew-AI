# How CareerCrew works today

> **Out of date.** This walk-through ends at P2-02. For the system as it is now, read
> `docs/context/system-review.md`.

> A map of the running system as it is built so far (after P2-02), for someone who has not seen the project.
> It follows one request from start to finish and says which file does what. Update it when a story changes
> the path a request takes. For the plan of what is still to come, see `docs/blueprint/01-how-it-works.md`.

## 1. What the system does right now

You send a job posting. About a minute later you can fetch a structured list of what that posting asks for:
a role title and a list of requirements, each marked "must" or "nice". Tailoring the resume itself is not
built yet; the steps for it exist only as placeholders.

The work is split between two programs so that the caller never waits for a slow AI model:

- The **API** accepts the request, hands it to a queue and answers immediately with a run ID.
- The **Worker** takes requests from the queue one at a time and does the slow work.

A **run** is one such request. Its **run ID** (32 hexadecimal characters, created by the API) is the handle
for everything about it: the stored status, the log lines and the trace.

## 2. The parts and how they are connected

```mermaid
flowchart LR
    you([You: curl or a browser])

    subgraph apiproc["make api"]
        api["API<br/>FastAPI app, port 8000"]
        apisc["Dapr sidecar<br/>port 3500"]
    end

    subgraph workerproc["make worker"]
        workersc["Dapr sidecar<br/>port 3501"]
        worker["Worker<br/>FastAPI app, port 8001"]
    end

    subgraph stack["make up (Docker containers)"]
        rabbit[("RabbitMQ<br/>the queue")]
        redis[("Redis<br/>run state and checkpoints")]
        ollama["Ollama, port 11434<br/>careercrew-guard and qwen3:4b"]
        aspire["Aspire Dashboard<br/>port 18888, traces"]
    end

    you -- "1. POST /runs" --> api
    api -- "2. save 'queued', 3. publish" --> apisc
    apisc -- "state" --> redis
    apisc -- "message" --> rabbit
    rabbit -- "4. delivery" --> workersc
    workersc -- "5. POST /runs" --> worker
    worker -- "6. safety check, 7. Reader" --> ollama
    worker -- "state and checkpoints" --> workersc
    workersc --> redis
    you -- "8. GET /runs/{id}" --> api
    api -. "spans" .-> aspire
    worker -. "spans" .-> aspire
```

What each box is:

- **API** (`apps/api`). A small web application written with FastAPI, a Python web framework. It has three
  addresses: `GET /health`, `POST /runs` and `GET /runs/{run_id}`. It never calls an AI model.
- **Worker** (`apps/worker`). Also a FastAPI application, but nobody calls it directly. Its only caller is
  its own sidecar, which delivers queued runs to it.
- **Dapr sidecar.** Dapr is a helper program that runs next to each application. The application makes plain
  HTTP calls to the sidecar on `localhost` ("save this value", "publish this message"), and the sidecar talks
  to the real infrastructure. Which infrastructure is decided by small YAML files called **components**
  (`components/local/`). This is what lets the same code use RabbitMQ and Redis on a laptop and Azure services
  later: only the component files change. `make api` and `make worker` each start an app and its sidecar.
- **RabbitMQ.** A message broker: a program that holds messages in a queue until a consumer takes them. It is
  why a run survives the Worker being stopped. Component file: `components/local/jobs.yaml`.
- **Redis.** A key-value store: you save a value under a name and read it back by that name. It holds each
  run's status and the workflow's checkpoints. Component file: `components/local/statestore.yaml`.
- **Ollama.** A program that runs AI models on your own machine and exposes them over HTTP in the same format
  OpenAI's service uses. Two models are used: `careercrew-guard` (a classifier that judges whether a text
  carries hidden instructions) and `qwen3:4b` (a general language model that reads the posting).
- **Aspire Dashboard.** A web page that shows **traces**. A trace is the recorded timeline of one request
  across all programs; each timed piece of it is called a **span**.

## 3. One run, step by step

```mermaid
sequenceDiagram
    autonumber
    actor You
    participant API
    participant Redis
    participant RabbitMQ
    participant Worker
    participant Guard as Ollama (careercrew-guard)
    participant Qwen as Ollama (qwen3 4b)

    You->>API: POST /runs with resume_file and job_posting
    API->>API: check size and shape, create run_id
    API->>Redis: save status queued
    API->>RabbitMQ: publish RunRequest to topic runs
    API-->>You: 202 with run_id, status queued

    RabbitMQ->>Worker: deliver RunRequest (POST /runs)
    Worker->>Redis: read status, then save running
    Worker->>Redis: is there a checkpoint for this run?
    Note over Worker: Reader step
    Worker->>Guard: is this posting safe?
    Guard-->>Worker: safe, or unsafe + category
    Worker->>Qwen: list the role title and requirements (JSON)
    Qwen-->>Worker: JSON that must fit a fixed shape
    Worker->>Redis: checkpoint after the Reader
    Note over Worker: Profile, Match, Tailor, Critic, Approve (placeholders)
    Worker->>Redis: one checkpoint after each step
    Worker->>Redis: save status succeeded and the result
    Worker-->>RabbitMQ: SUCCESS (remove the message)

    You->>API: GET /runs/RUN_ID
    API->>Redis: read status and result
    API-->>You: 200 with status succeeded and the result
```

The calls to Redis and RabbitMQ all go through the sidecars; they are left out of this picture to keep it
readable.

### In the API

1. **The request arrives.** `BodySizeLimit` in `apps/api/src/careercrew_api/limits.py` looks at the
   `Content-Length` header and refuses anything over 5 MB before the body is read into memory.
2. **The body is validated.** `RunSubmission` in `apps/api/src/careercrew_api/schemas.py` describes what a
   caller may send. FastAPI checks the JSON against it and answers 422 if it does not fit. Unknown fields are
   rejected, which is why a caller cannot choose their own run ID.
3. **The run is created and queued.** `create_run` in `apps/api/src/careercrew_api/main.py` builds a
   `RunRequest` (this creates the run ID), saves the status `queued`, then publishes the request. Saving comes
   first so that the Worker's later statuses can never be overwritten by a late `queued`.
4. **Publishing** is `DaprJobPublisher.publish` in `apps/api/src/careercrew_api/publisher.py`: one HTTP POST to
   the sidecar at `/v1.0/publish/jobs/runs`, where `jobs` is the component name and `runs` the topic.
5. **The caller gets 202** with the run ID. The API's part is over in milliseconds.

### In the Worker

6. **Subscription.** When the Worker starts, its sidecar asks it `GET /dapr/subscribe`. The Worker answers
   "topic `runs` on component `jobs`, deliver to my `/runs` route" (`subscriptions` in
   `apps/worker/src/careercrew_worker/main.py`). From then on the sidecar forwards each queued message.
7. **Delivery.** `handle_run` in the same file receives the message. The reply it returns is the
   acknowledgement: `SUCCESS` removes the message from the queue, `RETRY` asks for it again later, `DROP`
   throws it away. A message that is not a valid `RunRequest` is dropped.
8. **Bookkeeping.** `process_run` in `apps/worker/src/careercrew_worker/processor.py` reads the run's status.
   If the run already finished (the same message can arrive twice), it stops. Otherwise it saves `running`
   and starts the workflow.
9. **The workflow.** `run_tailoring` in `packages/agents/src/careercrew_agents/workflow.py` first asks whether
   a checkpoint exists for this run. If so, it continues from there; if not, it starts at the first step.
10. **Reader step, part one: the safety check.** `ReaderStep` in
    `packages/agents/src/careercrew_agents/steps.py` sends the posting to
    `LlamaGuardSafetyCheck.check` (`apps/worker/src/careercrew_worker/safety.py`). The verdict is logged,
    put on the trace and kept with the run. A flagged posting is still read; a check that cannot be made
    fails the run.
11. **Reader step, part two: the Reader agent.** `ReaderAgent.extract` in
    `packages/agents/src/careercrew_agents/reader.py` wraps the posting in `<job_posting>` tags, sends it to
    `qwen3:4b` with the instructions from `prompts/reader.v1.md`, and requires the answer to fit a fixed JSON
    shape. The agent has no tools, so there is nothing a manipulated model could do except return a wrong
    list. The run ID is added by the code, never taken from the model.
12. **The remaining steps** (Profile, Match, Tailor, Critic, Approve) pass fixed values along. Approve ends
    the workflow and hands back the requirements as the result.
13. **The result is saved.** `process_run` saves `succeeded` with the result, or `failed` with a short reason
    if the model or the safety check could not be used. `handle_run` answers `SUCCESS`.

### Back in the API

14. **Fetching the result.** `get_run` in `apps/api/src/careercrew_api/main.py` reads `run:<id>` from Redis
    and returns it, or 404 if there is no such run.

## 4. Inside the workflow

```mermaid
flowchart LR
    start([RunRequest]) --> reader
    subgraph readerstep["reader (real)"]
        reader["safety check"] --> agent["Reader agent"]
    end
    agent -- JobRequirements --> profile["profile<br/>(placeholder)"]
    profile -- ResumeProfile --> match["match<br/>(placeholder)"]
    match -- MatchReport --> tailor["tailor<br/>(placeholder)"]
    tailor -- TailoredResume --> critic["critic<br/>(placeholder)"]
    critic -- "rejected, round < 3" --> tailor
    critic -- "approved, or round 3" --> approve["approve<br/>(placeholder)"]
    approve --> result([result])
```

The workflow engine is Microsoft Agent Framework. Each box is a **step** (the framework's word is "executor"):
a class with a method that receives one typed message and sends another. The framework decides which step
runs next from the type of the message and the arrows defined in `build_workflow`. The typed messages on the
arrows are defined in `packages/contracts/src/careercrew_contracts/models.py`.

After every step the framework saves a **checkpoint**: a snapshot of which messages are waiting for which
step, plus a small dictionary the steps share. `DaprCheckpointStorage` in
`packages/dapr/src/careercrew_dapr/checkpoints.py` writes these to Redis through the sidecar. If the Worker
stops in the middle of a run, the message is still in RabbitMQ; after a restart it is delivered again and the
workflow continues after the last finished step instead of starting over.

## 5. Where the data is

Everything lives in Redis under three kinds of key. `docker exec dapr_redis redis-cli keys '*<run_id>*'` lists
them for one run.

| Key | Written by | Holds |
| --- | --- | --- |
| `run:<run_id>` | API, then Worker | Status (`queued`, `running`, `succeeded`, `failed`), result, error |
| `checkpoints:<run_id>` | Worker | The ordered list of this run's checkpoint IDs |
| `checkpoint:<run_id>:<checkpoint_id>` | Worker | One checkpoint: waiting messages and shared state |

## 6. Where the code is

| Folder | What it is for |
| --- | --- |
| `apps/api` | The API program |
| `apps/worker` | The Worker program, including the class that asks the safety model (`safety.py`) |
| `packages/contracts` | The shapes of every message and stored value, as Pydantic models |
| `packages/ports` | Interfaces the apps depend on, and the errors those interfaces raise |
| `packages/dapr` | The classes that talk to the Dapr sidecar: run state and checkpoints |
| `packages/agents` | The workflow, its steps, the Reader agent and the prompt files |
| `packages/telemetry` | Tracing set-up, shared by both programs |
| `components/local` | Dapr component files: which real service is behind each name |
| `models` | The file that defines the `careercrew-guard` model and its policy |
| `evals` | Tests that call the real models (`make eval`) |

A **port** is an interface: a description of what something can do, with no code that does it. An **adapter**
is a class that does it for one specific technology. The apps are written against ports, and the adapters are
chosen when the program starts. That is why the tests can replace Redis, RabbitMQ and the models with small
fakes.

## 7. When something goes wrong

Start from the run ID. Three places tell you what happened:

- **The status:** `curl localhost:8000/runs/<run_id>`. A `failed` run carries a short reason in `error`.
- **The Worker's terminal:** its own lines start with `INFO:` or `WARNING:` followed by `careercrew_...`.
- **The trace:** http://localhost:18888, Traces, filter `run_id` equals the ID.

| What you see | Where the run is stuck | Look at |
| --- | --- | --- |
| `POST /runs` answers 422, 413 or 411 | Steps 1–2 | The response body; `schemas.py`, `limits.py` |
| `POST /runs` answers 503 | Steps 3–4 | Is Redis (`dapr_redis`) or RabbitMQ running? The `make api` terminal |
| Status stays `queued` | Steps 6–7 | Is the Worker running and subscribed? RabbitMQ admin at http://localhost:15672 |
| Status stays `running` | Steps 9–12 | The Worker's terminal; the model may still be answering |
| `failed`: `Could not reach the safety model` | Step 10 | `make models`; memory (the safety model needs about 6 GB) |
| `failed`: `Could not reach the model` or `did not fit the expected shape` | Step 11 | `make models`; start the Worker with `make worker` |
| Worker repeats `asking Dapr to retry` | Steps 8 or 13 | Redis is unreachable from the Worker's sidecar |

`docs/runbooks/troubleshooting.md` has the detail for each of these.
