# Backlog

The ordered list of stories. **This is the plan Claude works from**: `/next` picks the first story that isn't done.
You don't need to remember or phrase anything.

- **Status values:** `todo`, `in-progress`, `done`.
- **Rules:** work top to bottom; one story `in-progress` at a time; a story is `done` only when every acceptance
  criterion is checked and `make check` passes.
- **Source:** stories are cut from `docs/blueprint/03-build-plan.md`. Later phases are refined into stories with
  `/refine-phase <n>` when the previous phase is finished.

---

## Phase 1 — Local foundation (3–8 Oct)

**Phase goal:** `POST /runs` reaches the Worker over Dapr, which calls a local model and saves a result, with the
whole trace visible.

### P1-01 · Project tooling works
- **Status:** done
- **Story:** As the developer, I can run one command to check the whole project, so I trust every later change.
- **Acceptance criteria:**
  - [x] `make setup` completes; `.env` and `secrets/local.json` exist
  - [x] `make check` passes (lint, types, 6 tests)
  - [x] First commit exists on `main`
- **Refs:** README quick start; ADR-0006

### P1-02 · Local stack runs
- **Status:** done
- **Story:** As the developer, I have free local stand-ins for every Azure service, so I can build without the cloud.
- **Acceptance criteria:**
  - [x] `make up` starts documentdb, rabbitmq, azurite, aspire, ollama, and Dapr's Redis
  - [x] `make models` has pulled `qwen3:4b`, `phi4-mini`, `nomic-embed-text`
  - [x] Aspire Dashboard opens at http://localhost:18888; RabbitMQ admin at http://localhost:15672
  - [x] `secrets/local.json` contains the Azurite development key
- **Refs:** `compose.yaml`; `components/local/`; blueprint `02-tech-ladder.md` (cards 10–11)

### P1-03 · API service accepts a run
- **Status:** done
- **Story:** As a user, I can submit a resume and job posting and get a run ID back immediately.
- **Acceptance criteria:**
  - [x] `apps/api`: FastAPI app with `GET /health` and `POST /runs`
  - [x] `POST /runs` validates the body as `RunRequest` and publishes it to the Dapr `jobs` component
  - [x] Invalid input returns HTTP 422; tests cover valid and invalid requests (Dapr mocked)
  - [x] Runs locally with `dapr run`; the message is visible in RabbitMQ
  - [x] `make api` (or similar) starts it; documented in README
- **Refs:** AGENTS.md §3; blueprint `01-how-it-works.md` (step 0)

### P1-04 · Worker processes a run
- **Status:** done
- **Story:** As the system, I pick up queued runs, call a model, and save the result, so runs complete in the background.
- **Acceptance criteria:**
  - [x] `apps/worker` subscribes to `jobs` through Dapr
  - [x] A `ChatModel` port with an OpenAI-compatible adapter (Ollama locally), chosen by environment variables
  - [x] The Worker makes one model call and saves `{run_id, status, result}` in the Dapr `statestore`
  - [x] `GET /runs/{run_id}` on the API returns the saved state
  - [x] Unit tests use recorded model responses (no live model calls)
- **Refs:** blueprint `02-tech-ladder.md` (cards 5, 11)

### P1-05 · One trace across the system
- **Status:** done
- **Story:** As the developer, I can see one request end to end, so I can debug anything.
- **Acceptance criteria:**
  - [x] A shared `packages/telemetry` sets up OpenTelemetry for any service
  - [x] Trace context flows API → Dapr → Worker → model call; every span carries `run_id`
        (every span the services create; the Dapr sidecars' own spans are in the same trace but cannot be tagged)
  - [x] One trace in the Aspire Dashboard shows the whole path for a single run
  - [x] Runbook updated with "how to find a run's trace"
- **Refs:** blueprint `02-tech-ladder.md` (card 16)

### P1-06 · Repo on GitHub with CI
- **Status:** done
- **Story:** As the developer, every change is checked automatically, so bad code can't reach `main`.
- **Acceptance criteria:**
  - [x] Repo pushed to GitHub (private for now, by the developer's choice on 4 Oct); CI workflow is green
  - [x] Dependabot is enabled and opens its first update pull request
- **Deferred (developer's decision, 4 Oct):** branch protection on `main` (pull request + passing checks required).
  GitHub enforces it on a private repository only with a paid plan; add it when the repository goes public.
  Until then the rule is kept by habit: every change goes through a pull request (AGENTS.md §7).
- **Refs:** `.github/workflows/ci.yml`, `.github/dependabot.yml`

---

## Phase 2 — Agents, locally (9–15 Oct)

**Phase goal:** all four features work locally on free models, with the live view.

### P2-01 · Agent Framework workflow with checkpoints
- **Status:** done
- **Story:** As the system, I run a tailoring request as a resumable workflow.
- **Acceptance criteria:**
  - [x] Workflow skeleton: Reader → Profile → Match → Tailor ⇄ Critic → Approve (steps can be stubs)
  - [x] Checkpoints saved to the Dapr `statestore` (seen in the local Redis on 6 Oct: seven per run)
  - [x] Killing the Worker mid-run and restarting resumes from the last checkpoint (test; also done live on
        6 Oct, see the runbook)
- **Refs:** ADR-0007; blueprint `01-how-it-works.md` (part 3)

### P2-02 · Reader agent and safety check
- **Status:** done
- **Story:** As the system, I extract job requirements from untrusted text without risk.
- **Acceptance criteria:**
  - [x] `SafetyCheck` port with a local adapter (Llama Guard on Ollama)
        (`careercrew-guard`: `llama-guard3:8b` with this project's policy, through the OpenAI-compatible API)
  - [x] Reader agent has **no tools** and returns only `JobRequirements`
  - [x] Eval: a posting with hidden instructions is flagged and output is still valid
        (two of five hand-written attacks are flagged; all five still give valid output; the three misses
        are expected failures in `evals/test_reader.py`, see ADR-0008)
- **Refs:** ADR-0008; blueprint `02-tech-ladder.md` (card 7)

### P2-03 · Profile step with vectors in DocumentDB
- **Status:** done
- **Story:** As the system, I turn a resume into a searchable profile.
- **Acceptance criteria:**
  - [x] `DocumentReader` port with a Docling adapter
        (DOCX only: `docling-slim[format-docx]`, no PyTorch; PDF needs Docling's layout models)
  - [x] Profile and per-line embeddings stored with `pymongo`
        (seen live on 11 Oct through both sidecars: `Stored resume <id>: 10 lines`, and a second run of a
        stored resume was skipped)
  - [x] A vector query returns the right line for a sample requirement (test)
        (the test is the live eval `evals/test_profile.py`, run by `make eval`, not part of `make check`;
        it needs `DOCUMENTDB_URI` exported. Passed on 11 Oct, run by the developer)
- **Refs:** ADR-0009; ADR-0003

### P2-04 · MCP server with resume tools
- **Status:** done
- **Story:** As an agent, I look up resume evidence through standard tools.
- **Acceptance criteria:**
  - [x] MCP server exposing `search_resume` and `get_resume_line`
        (`apps/mcp` on the `mcp` SDK 2.3, `make mcp`; both tools called live on 11 Oct)
  - [x] Works from MCP Inspector and from the workflow's Match step
        (Match step: a live run on 11 Oct found 4 of 5 requirements met with the right lines.
        MCP Inspector: tried by the developer on 11 Oct)
- **Refs:** ADR-0010; ADR-0009

### P2-05 · Tailor and Critic loop
- **Status:** done
- **Story:** As a user, I get a tailored resume with no invented claims.
- **Acceptance criteria:**
  - [x] Tailor returns `TailoredResume` + `ChangeLog`; prompts live in files
        (`tailor.v1.md`, `critic.v1.md` and their reminders; one model call per line)
  - [x] Critic (different model family) gives a verdict per changed line using `get_resume_line`
        (`phi4-mini`; the step's code fetches the line through the tool, the model has no tools: ADR-0011)
  - [x] Loop stops at approval or 3 rounds
        (a change still refused after round 3 is left out; live run on 11 Oct ended in round 2)
  - [x] Eval: a planted fake claim is rejected
        (`evals/test_critic.py`: nine planted or inflated claims refused; two honest rewordings are wrongly
        refused and kept as expected failures)
- **Refs:** ADR-0011

### P2-06 · Interview Coach over A2A
- **Status:** done
- **Story:** As a user, I get interview questions based on my gaps.
- **Acceptance criteria:**
  - [x] `apps/coach` is a separate service with an A2A Agent Card
        (`make coach`, port 8003; the card is at `/.well-known/agent-card.json`; official `a2a-sdk` 1.2)
  - [x] The Worker sends gaps over A2A and receives typed questions
        (`CoachRequest` in, `InterviewQuestions` out; a live run on 11 Oct returned two questions; the
        mock interview with scored answers from the blueprint is not part of this story)
- **Refs:** ADR-0012

### P2-07 · Mission Control with AG-UI
- **Status:** done
- **Story:** As a user, I watch every step of my run live.
- **Acceptance criteria:**
  - [x] Every workflow step emits AG-UI events; the API streams them over SSE
        (the Worker records `RunEvent`s; `GET /runs/{run_id}/events` sends them as AG-UI events; seen live
        on 11 Oct: 20 events of one run, as they happened)
  - [x] React + Vite app shows a live timeline and run graph, with a trace link per step
        (`apps/web`; driven through a real run in a headless browser on 12 Oct: steps lit up in order, 20
        timeline entries, the result shown, a late page replayed the run, and a trace link opened that
        trace in the Aspire Dashboard)
- **Refs:** ADR-0013

### P2-08 · Human approval and DOCX
- **Status:** done
- **Story:** As a user, I approve or reject each change before the file is made.
- **Acceptance criteria:**
  - [x] Workflow pauses after the Critic and resumes on my decision
        (Agent Framework's own pause, kept in the checkpoint; `POST /runs/{run_id}/decision`; seen live on
        12 Oct, also from Mission Control's "Your decision" panel)
  - [x] Approved result saved as DOCX through the Dapr `files` binding
        (`tailored/<run_id>.docx`: the original file with the accepted lines replaced)
  - [x] Rejecting a line removes it from the DOCX (test)
        (`test_rejecting_a_line_keeps_the_resumes_own_wording_of_it_in_the_file`, with the real writer;
        also checked live: the rejected wording was not in the file, the original was)
- **Refs:** ADR-0014

---

## Phases 3–5

Not yet broken into stories. When Phase 2 is done, run `/refine-phase 3`; Claude will propose stories from the
build plan for you to approve.

| Phase | Goal |
| --- | --- |
| 3 · Azure + AI-200 (16–22 Oct) | The same app on Azure by changing configuration; exam on 22 Oct |
| 4 · DevOps and quality (23 Oct–5 Nov) | Evals, security gates, safe releases, dashboards |
| 5 · Kubernetes + stretch (6–19 Nov) | Same images on AKS with GitOps; optional fine-tune; showcase |
