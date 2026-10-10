# ADR-0010: The resume tools are an MCP server on the Python SDK; Match is a score threshold

- **Status:** Accepted
- **Date:** 2026-10-11

## Context

P2-04 asks for an MCP server with `search_resume` and `get_resume_line` that works from MCP Inspector and
from the workflow's Match step. The blueprint names the MCP Python SDK as the open piece and Azure Functions
as the host, with `func start` locally. Five facts shaped the design:

- The server must embed the query, so it needs the embedder and the resume store. Both lived in the Worker,
  and one app must not import another.
- The SDK that installs today is `mcp` 2.3. Its server class is `MCPServer` (version 1's `FastMCP` is gone),
  it checks tool arguments against their type annotations, and it sends OpenTelemetry trace context with
  every call.
- AGENTS.md §3: agents run only at Reader, Tailor, Critic and Coach. The blueprint draws Match as code.
- ADR-0009: no resume text travels between steps or into checkpoints.
- Measured on 11 Oct with `nomic-embed-text` on the sample resume: a line that supports a requirement
  scores 0.60 to 0.83, an unrelated line 0.37 to 0.52. But "Fluent in Japanese" scores 0.68 against
  "Fluent in English and Urdu".

## Decision

1. **`apps/mcp` is a web app on the official `mcp` SDK, served by uvicorn** like the API and the Worker
   (`make mcp`, port 8002, its own Dapr sidecar for the database secret). Azure Functions hosting is Phase 3.
2. **One `POST /mcp` is one tool call**, answered with JSON; the server keeps no session
   (`stateless_http`, `json_response`). Any instance can answer any call, which suits Functions later.
3. **Two read-only tools over the ports.** `ResumeLookup` is plain code over `Embedder` and `ResumeStore`;
   `server.py` publishes it. Arguments are limited by their annotations (`resume_id` is 64 hex characters,
   `query` 2 to 500 characters, `k` 1 to 10) and refused before any lookup. An outage answers with the
   adapter's own message; any other error answers with the tool's name only.
4. **No sign-in yet; the server answers only to this machine.** uvicorn listens on `127.0.0.1`, and the
   `Host` and `Origin` check is passed to the SDK explicitly, because the SDK turns it off without notice
   for a host that is not a loopback name. `MCP_ALLOWED_HOSTS` adds names; it never disables the check.
   A page served from `localhost` passes it: the check is against other sites, not other local programs.
5. **Shared code moved out of the Worker.** New `packages/models` holds `open_model_client` and
   `OpenAIEmbedder`; `packages/documentdb` gains `LazyResumeStore` and `resume_store_from_secret` (so it now
   depends on `packages/dapr`). `ResumeStore` gains `get_line`.
6. **The Match step depends on a `ResumeTools` port**, and the Worker's adapter (`McpResumeTools`) speaks
   MCP with the SDK's `Client`. Each call opens its own connection: the Worker starts and runs its first
   steps without the server, and a restarted server needs nothing from the Worker.
7. **Match is code with a score threshold.** `ResumeMatcher` makes one `search_resume` call per requirement
   and keeps, of the three closest lines, those scoring `MATCH_MIN_SCORE` (0.55) or more. A requirement with
   such a line is met; the others are gaps.
8. **`MatchReport` is `schema_version` 2 and carries evidence as line number and score**, never text.
   Whoever needs the words calls `get_resume_line`.
9. **"Met" means "a line on this subject exists", not "the claim holds".** The threshold cannot tell
   Japanese from Urdu. `evals/test_match.py` keeps that case as an expected failure; the Critic reads the
   lines themselves (P2-05).
10. **The server's `execute_tool <name>` span joins the caller's trace** through the SDK's own propagation.
    The SDK's spans go to OpenTelemetry's global provider, which this project does not set, so they are not
    exported; ours are.

## Alternatives considered

| Option | Why not |
| --- | --- |
| `func start` locally now (the blueprint's ladder) | Two new things in one story; the Functions programming model is Phase 3's subject |
| Copy the embedder into `apps/mcp` | Two embedders to keep in step; the developer asked for one |
| Match calls `ResumeStore` directly, with no MCP in the Worker | Faster and simpler, but the acceptance criterion and the blueprint route Match through the tool, and it proves the tool for the Critic |
| Agent Framework's `MCPStreamableHTTPTool` as the Worker's client | It is built to hand tools to an agent; Match is code. P2-05 will need it for the Critic |
| One long-lived connection from the Worker | The Worker would fail to start, or need reconnect logic, whenever the server is down |
| A model judges each requirement | An agent where the rules allow none, and a model call per requirement on a CPU |
| A higher threshold (0.70) to drop the Japanese case | Loses true matches: "Python" against a skills line scores 0.60 |
| Evidence with the line's text in the report | Resume text in every later checkpoint (ADR-0009) |

## Consequences

- Good: the same two tools serve the workflow, MCP Inspector and, later, the Critic and outside clients.
- Good: a live run on 11 Oct found four of five requirements met with the right lines, and the checkpoint
  holds line numbers only.
- Cost: a run now needs a third service. With the MCP server down the run fails at Match, about a minute in.
- Cost: one HTTP connection and one embedding call per requirement (measured: fifteen requirements in
  15 seconds, the first call waiting while Ollama loads the embedding model).
- Cost: a match report can call a requirement met on the strength of a line that says something else. Later
  steps must treat evidence as a lead to check.
- Cost: the threshold is tied to the embedding model. Changing `MODEL_EMBEDDING` means running
  `evals/test_match.py` again and probably a new `MATCH_MIN_SCORE`.
- Cost: `packages/documentdb` depends on `packages/dapr`; a service that used the store without Dapr would
  carry it along.
- Cost: this departs from the blueprint's "Local: `func start`" step until Phase 3.
- Cost: `mcp` 2 is a new major version; examples written for version 1 do not run against it.
- Reverse: the `ResumeTools` port hides MCP from the workflow; a direct adapter over `ResumeStore` would
  replace `McpResumeTools` without touching the Match step.
