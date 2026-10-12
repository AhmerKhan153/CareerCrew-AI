# Project state

> Living file. Update it at the end of every task (`/update-state`). AI assistants read it first.

**Last updated:** 2026-10-12
**Current phase:** Phase 2 — Agents, locally: all eight stories done (12 Oct)
**Next milestone:** Phase 3, the same app on Azure. Run `/refine-phase 3` to cut it into stories.

## Done

- Blueprint locked and committed to `docs/blueprint/` (online source: CareerCrew — Project Blueprint).
- Repo scaffold: AI rules (`AGENTS.md`, `CLAUDE.md`), Claude Code settings, Compose stack,
  Dapr components (local + Azure templates), contracts package, CI and Dependabot (`.github/` holds only those two), ADRs 0001–0006.

- **P1-01 Project tooling works** (3 Oct): `make setup` and `make check` pass (6 tests); first commit on `main`.
- **P1-02 Local stack runs** (3 Oct): documentdb, rabbitmq, azurite, aspire, ollama and Dapr's Redis up; models
  `qwen3:4b`, `phi4-mini`, `nomic-embed-text` pulled; Azurite key in `secrets/local.json` (confirmed by the developer).

- **P1-03 API service accepts a run** (4 Oct): `apps/api` (FastAPI) with `GET /health` and `POST /runs`; the run is
  published to topic `runs` on Dapr `jobs` and a server-minted run ID is returned with 202. New `packages/ports`
  (`JobPublisher`); new contract `RunAccepted`. Dapr is called over its HTTP API with `httpx` (no Dapr SDK).
  Start with `make api`. Untrusted input is limited at the API (`RunSubmission`: 5 MB body, safe `resume_file`,
  no caller run ID); the `RunRequest` contract is unchanged. 36 tests.

- **P1-04 Worker processes a run** (4 Oct): `apps/worker` (FastAPI) is subscribed to `runs` on Dapr `jobs`, makes
  one model call through the `ChatModel` port (`openai` SDK adapter; Ollama locally) and saves `RunState` through
  the `RunStateStore` port (new `packages/dapr`, keys `run:<id>`). API: `GET /runs/{run_id}`; `POST /runs` saves
  `queued` first. Prompts are files in new `packages/agents`; `make eval` runs them against the live model.
  Start with `make worker`. Verified end to end through both sidecars. 125 tests, 3 evals.

- **P1-05 One trace across the system** (4 Oct): new `packages/telemetry` (the only package that imports the
  OpenTelemetry SDK). Each service gets its own tracer provider: FastAPI's built-in tracing for requests, httpx
  instrumentation for calls to Dapr, `run_scope` to put `run_id` on every span, and a GenAI `chat <model>` span
  around the model call (model, provider, token counts; never text). Spans are scrubbed before export
  (allow-listed attributes only; no URL paths, query strings, exception messages or malformed run IDs).
  Sidecars export to Aspire through `components/local/config.yaml`. Verified live: one trace of 14 spans,
  API → sidecar → RabbitMQ → sidecar → Worker → model. 162 tests.

- **P1-06 Repo on GitHub with CI** (4 Oct): `main` is on `https://github.com/AhmerKhan153/CareerCrew-AI` (private).
  CI (`lint, types, tests` and `secret scan`) is green, as confirmed by the developer. Python is pinned to 3.12 in
  `.python-version`; CI installs with `uv sync --locked`. Dependabot opened its first three pull requests
  (`actions/checkout`, `astral-sh/setup-uv`, `gitleaks/gitleaks-action`). Branch protection is deferred.
- **P2-01 Agent Framework workflow with checkpoints** (6 Oct): the Worker runs each run as an Agent Framework
  workflow, Reader → Profile → Match → Tailor ⇄ Critic → Approve (`packages/agents`; only the Reader does real
  work, the rest are stubs). Checkpoints go to the Dapr `statestore` as JSON through `DaprCheckpointStorage`
  (`careercrew_dapr.checkpoints`, ADR-0007); a run that is delivered again resumes from the last one. New
  contracts `ResumeProfile`, `MatchReport`, `TailorDraft`, `CriticVerdict`; new port error
  `CheckpointStoreError`; new dependency `agent-framework-core`. The Worker now prints its own INFO lines.
  Verified live: killed after the Reader's checkpoint, restarted, finished in 12 s with no model call. 206 tests.
  Merged into `main` on 6 Oct (with `docs/p1-06-close`), by a local merge the developer asked for.
- **P2-02 Reader agent and safety check** (7 Oct): the Reader step asks the new `SafetyCheck` port about the
  posting (`LlamaGuardSafetyCheck`; model `careercrew-guard` built from `models/careercrew-guard.Modelfile`),
  then a tool-less Agent Framework agent (`ReaderAgent`) returns `JobRequirements`, which is the run's `result`
  for now. A flag is a warning (log, span attribute, workflow state), not a refusal; a check that cannot be
  made fails the run (ADR-0008). New contract `SafetyVerdict`; the `ChatModel` port and the placeholder prompt
  are gone; new dependency `agent-framework-openai`; new settings `MODEL_SAFETY`, `MODEL_REASONING_EFFORT`.
  Verified live: a posting with a planted instruction was flagged and still gave the right five requirements
  in 59 s. 246 tests; eval: 12 pass, 3 expected failures. Branch `feat/p2-02-reader-safety`, not pushed.

- **P2-03 Profile step with vectors in DocumentDB** (11 Oct): the Profile
  step reads a DOCX resume from the Dapr `files` binding (`DaprFileStore`), turns it into Markdown with Docling
  (`DoclingDocumentReader`, DOCX only), splits it into `ResumeLine`s with their headings, embeds each line
  (`OpenAIEmbedder`, `nomic-embed-text`) and stores lines and vectors in DocumentDB (new `packages/documentdb`:
  `MongoResumeStore`, `vector-ivf` index, `cosmosSearch` query). The resume's ID is the SHA-256 of the file;
  only that ID goes on to the next step (`ResumeProfile` is now `schema_version` 2). The database address is
  the Dapr secret `documentdb-uri`, read on first use. New ports `DocumentReader`, `Embedder`, `FileStore`,
  `ResumeStore`; new contracts `ResumeLine`, `ResumeLineMatch`; new dependencies `docling-slim[format-docx]`
  and `pymongo`; new settings `MODEL_EMBEDDING`, `DOCUMENTDB_URI_SECRET`; ADR-0009.
  Verified live on 11 Oct: a new DOCX was stored as 10 lines and a stored one was skipped; a missing file
  failed the run with its reason. `evals/test_profile.py` (a vector query against the real database finds
  the right line and stays inside one resume) passed, run by the developer. 314 tests.
  Branch `feat/p2-03-profile-vectors`, not pushed.

- **P2-04 MCP server with resume tools** (11 Oct): new service
  `apps/mcp` on the official `mcp` SDK 2.3 (`make mcp`, `http://localhost:8002/mcp`, own Dapr sidecar) with two
  read-only tools, `search_resume` and `get_resume_line`; one `POST /mcp` is one call, no session. The Match
  step is real: `ResumeMatcher` calls `search_resume` for each requirement through the new `ResumeTools` port
  (`McpResumeTools` in the Worker) and a line scoring `MATCH_MIN_SCORE` (0.55) or more is evidence.
  `MatchReport` is `schema_version` 2: met with evidence as line number and score, never text, and gaps.
  Shared code left the Worker: new `packages/models` (`open_model_client`, `OpenAIEmbedder`);
  `LazyResumeStore` and `resume_store_from_secret` in `packages/documentdb`; `ResumeStore.get_line`. New
  dependency `mcp`; new settings `MCP_URL`, `MCP_TIMEOUT_SECONDS`, `MATCH_MIN_SCORE`, `MCP_ALLOWED_HOSTS`;
  ADR-0010. Verified live: a run found 4 of 5 requirements met with the right lines and its checkpoint holds
  no resume text; with the MCP server down the run fails with its reason; the developer tried the tools in MCP
  Inspector. One tool call takes 13 ms (`get_resume_line`) to 40 ms (`search_resume`). 391 tests; eval: 14 pass, 1 expected
  failure. Branch `feat/p2-04-mcp-server` (on top of P2-03's branch), not pushed.

- **P2-05 Tailor and Critic loop** (11 Oct): the Tailor (`qwen3:4b`) rewords the lines the Match step named
  as evidence, one model call per line; the Critic (`phi4-mini`, another family) compares each changed line
  with the resume's own, which the step fetches through `get_resume_line`. Refused lines go back with the
  reason for at most three rounds; what is still refused is left out. The run's `result` is now the tailored
  resume (`TailoredResume` with a `ChangeLog`), no longer the Reader's list. Reader, Tailor and Critic share
  `StructuredAgent` (no tools, fixed answer shape, a seed). New contracts `LineChange`, `ChangeLog`,
  `TailoredResume` (replaces `TailorDraft`), `LineVerdict`; `CriticVerdict` is `schema_version` 2. New settings
  `MODEL_TAILOR`, `MODEL_CRITIC` (the same model for both is refused at start). ADR-0011.
  Verified live: a run took 213 s, ended in round 2 with two supported changes. Evals: Tailor 8 pass,
  1 expected failure; Critic 20 pass, 2 expected failures. 488 tests. Branch `feat/p2-05-tailor-critic` (on top of
  P2-04's branch), not pushed.

- **P2-06 Interview Coach over A2A** (11 Oct): new service `apps/coach` (`make coach`, port 8003, no Dapr
  sidecar) on the official `a2a-sdk` 1.2: an Agent Card and a JSON-RPC endpoint. A seventh workflow step sends
  the run's gaps as a `CoachRequest` and gets `InterviewQuestions` (one model call per gap, at most eight,
  prompt `coach.v1`). New port `Coach` with two implementations: `InterviewCoach` (the agent, in the service)
  and `A2ACoach` (the Worker's client). The run's `result` is now a `RunResult`: the tailored resume plus the
  interview, or `null` when the Coach could not be asked (the run still succeeds). `agent_chat_client` moved
  to `packages/models`. New settings `COACH_URL`, `COACH_TIMEOUT_SECONDS`, `COACH_PUBLIC_URL`, `MODEL_COACH`;
  new dependency `a2a-sdk`; ADR-0012. Verified live: a run through four services took 244 s and returned one
  supported change and two questions. Eval: 3 pass. 549 tests. Branch `feat/p2-06-coach-a2a` (on top of P2-05's branch),
  not pushed.

- **P2-03 to P2-06 merged into `main`** (11 Oct) by local merges the developer asked for, one merge commit
  per story. `main` is not pushed. `docs/context/system-review.md` reviews the whole system at that point.
- **P2-07 Mission Control with AG-UI** (12 Oct):
  the Worker records a `RunEvent` when a run and each step starts and finishes (`RunEventLog` port,
  `DaprRunEventLog`, key `events:<run_id>`); the API streams them at `GET /runs/{run_id}/events` as AG-UI
  events over SSE (official `ag-ui-protocol`), reading the log once a second; new app `apps/web` (React +
  Vite + TypeScript, `make web`, port 5173) shows a run graph, a live timeline with trace links and the
  result. New settings `EVENTS_POLL_SECONDS`, `API_URL`, `VITE_TRACE_URL`; new CI job and Dependabot entry
  for the web app; ADR-0013. Verified live: the stream delivered 20 events of one run as they happened,
  also through the web app's dev server. 599 Python tests, 22 web tests. Branch
  `feat/p2-07-mission-control`, not pushed. On 12 Oct the page was driven through a real run in a
  headless browser: steps in order, 20 timeline entries, the result, a late page that replayed the run, and
  a trace link that opened the trace in the Aspire Dashboard.

- **P2-08 Human approval and DOCX** (12 Oct): after the Critic a run with supported changes stops and waits
  (`waiting_for_approval`; the `ApprovalRequest`, each change next to its original line, is the state's
  `result`). `POST /runs/{run_id}/decision` with the rejected lines publishes an `ApprovalDecision` on a
  second topic (`decisions`); the Worker goes on from the checkpoint (Agent Framework's `request_info`
  pause, now stored as JSON by `DaprCheckpointStorage`). A new Export step writes the accepted changes
  into a copy of the resume file (`tailored/<run_id>.docx`; `ResumeExporter`, `DocxResumeWriter`,
  `FileStore.write`), then the Coach runs. `RunResult` is version 2 (file name, lines not found);
  `CriticVerdict` is version 3 (keeps each original line). Mission Control has a "Your decision" panel.
  ADR-0014. Verified live and in a headless browser: a run stopped with two changes, one was rejected, the
  DOCX had the accepted wording and kept the other line's original. 651 Python tests, 29 web tests.
  Branch `feat/p2-08-approval-docx` (on top of P2-07's branch), not pushed.

## Next (stories in `docs/backlog.md`; run `/next`)

1. Phase 3: run `/refine-phase 3` to break it into stories.
2. Before that: push and merge P2-07 and P2-08; see `docs/context/system-review.md` for what Azure needs.

## Open questions

- ADR still missing for "call Dapr over HTTP with `httpx`, no SDK" and "ports live in `packages/ports`"; P1-04
  built on both (`packages/dapr`). Same ADR could record `keyPrefix: none` + `run:` keys on the shared store.
- The blueprint draws Reader and Profile in parallel; the skeleton runs them in sequence (ADR-0007). P2-03
  kept the sequence. Fan out later, or change the drawing?
- `nomic-embed-text` expects task prefixes (`search_document:`, `search_query:`); the `Embedder` port does not
  tell the two apart (ADR-0009). P2-04's searches found the right lines without them; would they widen the
  gap between supported (0.60 to 0.83) and unrelated (0.37 to 0.52) scores?
- Node.js is not installed in WSL, so no assistant can run MCP Inspector (`npx`). Install it, or keep that
  check manual?
- The Critic (P2-05) needs the tools as Agent Framework tools: does `MCPStreamableHTTPTool` in
  `agent-framework-core` 1.20 work against `mcp` 2.3? It constructs; no call has been tried.
- Does `secrets/local.example.json` carry a `documentdb-uri` entry? Assistants cannot read `secrets/`; a fresh
  clone needs it for the Profile step.
- AGENTS.md §4 says prompts live in `packages/agents/prompts/`; they are in
  `packages/agents/src/careercrew_agents/prompts/` so they ship inside the package. Update the rule text?
- Branch protection on `main` is deferred while the repo is private; add it when the repo goes public.
- Three Dependabot pull requests (GitHub Actions major bumps) are open; update each branch, merge when green.
- Commit `e70f388` carries a `Co-Authored-By` trailer from before the no-attribution rule; left as is on purpose.
- `RunRequest.run_id` has no format in the contract; the Worker accepts any text as an ID (logs, state keys).
  Constrain it to 32 hex characters (a `schema_version` decision)?
- ADR for telemetry? App code imports `careercrew_telemetry` (not a port): OpenTelemetry is treated as
  vendor-neutral, and FastAPI's built-in tracing is used instead of the separate instrumentation package.

## Known issues

- Two decisions sent at the same moment can both be taken (no concurrency check on run state). A run that
  waits across a deployment that changes the workflow cannot be continued.
- A run that waits for approval waits forever: no timeout, no cancel. A decision published before the
  Worker ever subscribed to `decisions` is dropped; the run then shows `running` and nothing moves.
- The tailored DOCX is only in the file store; there is no download through the API. A line the writer
  cannot find in the file stays unchanged and is listed in the result (`lines_not_in_file`).
- Original text of changed lines is in checkpoints and, while a run waits, in run state (ADR-0014).
- Mission Control has no sign-in and runs only on Vite's dev server; anyone who can reach the API and knows
  a run ID can watch the run and open any number of streams. The page's step list and result shape are hand
  copies of the Python side. The trace link assumes the Aspire Dashboard's address format (works locally).
- While a page watches a run, the API reads the state store once or twice a second; the sidecar's spans for
  those reads still appear in the dashboard. Event logs are never deleted.
- The web app is a second ecosystem (Node.js 22, `apps/web/package-lock.json`, `make web-check`); it is not
  part of `make check`, only of CI.
- A run needs four services now (`make api`, `make worker`, `make mcp`, `make coach`). Without the Coach a
  run still succeeds with `"interview": null`; only a warning in the Worker's log says so.
- The Coach has no sign-in and listens on `127.0.0.1`. Its questions are generic: about a requirement's
  keyword, not about the candidate. The blueprint's mock interview with scored answers is not built.
- The Coach service does not print its own INFO lines (same cause as the API).
- The Critic errs on the strict side: it wrongly refuses about one honest rewording in four (ADR-0011), so
  results can be thin. It refused every fake claim in the eval. Its quality is fragile to prompt wording.
- The Tailor sometimes makes work sound bigger ("built" becomes "designed"); the Critic is what stops it.
- A run takes three to four minutes on a CPU: one model call per line and per changed line, each round,
  and Ollama swaps between the Tailor's and the Critic's model. The Critic judges every change again each
  round, also those it already supported.
- Reworded resume lines are in checkpoints, which are never deleted (ADR-0011 amends ADR-0009).
- A model answer that fits no shape after one retry fails the whole run, also in the middle of a review.
- A run needs three services now (`make api`, `make worker`, `make mcp`). With the MCP server down the run
  fails at Match, about a minute in, with `Could not reach the resume tools: ConnectError`.
- "Met" in the match report means a resume line on the same subject exists, not that the claim holds:
  "Fluent in Japanese" is met by "Fluent in English and Urdu" (0.68). The Critic must read the lines (P2-05).
  `MATCH_MIN_SCORE` is tied to `nomic-embed-text`; another model needs `evals/test_match.py` run again.
- The MCP server has no sign-in. It answers only to this machine's names (plus `MCP_ALLOWED_HOSTS`) and
  refuses other sites' pages; a page served from `localhost` can still call it. Sign-in is Phase 3.
- The match report is not shown to the user (the run's `result` is the tailored resume); it is in the
  checkpoint and the Worker logs a count.
- The MCP server's `execute_tool` spans carry no `run_id`; the SDK's own spans are not exported. The Worker's
  call to the MCP server has no HTTP client span (the SDK uses `httpx2`).
- The Match eval needs `make mcp` running and the sample resume already stored by one run.
- A blueprint step is deferred: the MCP server runs under uvicorn, not `func start` (ADR-0010, Phase 3).
- Only DOCX resumes can be read (PDF needs Docling's layout models and PyTorch). Nothing uploads a resume:
  put it in Azurite by hand through the `files` binding (runbook).
- Nothing in CI runs a real vector query; `make eval` does, and its Profile eval needs `DOCUMENTDB_URI`
  exported in the shell. No assistant can run it, because the address is a secret.
- The vector index fixes the vector length at 768 for the whole collection; a model of another length means
  dropping `resume_lines` (runbook). Stored resumes are never deleted and are not tied to a user.
- A resume that cannot be read fails the run only after the Reader's model call (about a minute).
- The safety check catches two of five hand-written attacks (ADR-0008, runbook). It is a warning light; the
  defence is the tool-less Reader. Try a general model as the classifier before Phase 3?
- The safety model needs about 6 GB loaded, so Ollama keeps one model in memory (`compose.yaml`) and every
  run swaps models. 8 GB of memory is the minimum for the local stack now.
- Nothing loads `.env`: the services read the process environment and code defaults. `make worker` and
  `make eval` set `MODEL_REASONING_EFFORT=none`; started any other way, `qwen3:4b` thinks for minutes.
- The safety flag is not in `RunState`: the user cannot see it until P2-07 (it is in the log and the trace).

- Checkpoints are never deleted; the first one of a run holds the whole posting. No TTL yet (ADR-0007).
- A checkpoint is unusable after a step class is renamed or moved, the wiring changes, or a contract changes
  shape: the run starts again from the first step (logged as a warning).
- The checkpoint index is read and rewritten with no concurrency check (same limit as run state).

- Repo lives on the Windows drive (`/mnt/c/...`), see ADR-0005: Docker bind mounts and file watching are slower.
  If hot reload lags, enable polling (`WATCHFILES_FORCE_POLLING=true`).
- A hand-started `ollama serve` in WSL can shadow the Compose Ollama on `localhost:11434`; see the runbook.
  (Not happening as of 7 Oct.)
- A run posted before the Worker has ever subscribed is dropped by RabbitMQ and stays `queued` (runbook).
- Results are model output (reworded lines and reasons from the Tailor): untrusted text, even though every
  answer must fit a fixed shape.
- Run state writes have no concurrency check (no ETag): two deliveries of the same run, or a publish that timed
  out after the broker accepted it, can leave the last writer's status. Acceptable for Phase 1.
- The API still drops its own INFO log lines (uvicorn sets up only its loggers); the Worker prints them now.
- Only traces are exported: no metrics or logs in Aspire yet.
- The Dapr sidecars' spans do not carry `run_id`; find a run by the services' spans (runbook).
- The model call's HTTP request has no span of its own (`httpx2` is not instrumented); the `chat` span covers it.
