# ADR-0013: Run events are stored, streamed as AG-UI over SSE, and drawn by a small React app

- **Status:** Accepted
- **Date:** 2026-10-11

## Context

P2-07 asks that every workflow step emits AG-UI events, that the API streams them over SSE, and for a React +
Vite app with a live timeline and a run graph, with a trace link per step. Four facts shaped the design:

- The Worker runs the steps; the API is what a browser can reach. They share only Dapr.
- A page may be opened in the middle of a run, or reloaded.
- AG-UI defines the events an agent back end sends a front end. Five of them say exactly what a workflow
  step can say: `RUN_STARTED`, `STEP_STARTED`, `STEP_FINISHED`, `RUN_FINISHED`, `RUN_ERROR`.
- A run is redelivered after a crash, and its state is saved before its last event is recorded.

## Decision

1. **The Worker records plain `RunEvent`s** (a contract: type, step, a fixed detail such as "round 2", time,
   trace ID) through a `RunEventLog` port. Events are written by code and never carry text from a posting,
   a resume or a model. The Dapr adapter keeps one list per run in the `statestore` under `events:<run_id>`.
2. **Recording never fails a run.** An event that cannot be saved is logged and dropped.
3. **Only the API knows AG-UI.** `GET /runs/{run_id}/events` turns each `RunEvent` into the AG-UI event of the
   same meaning with the official `ag-ui-protocol` package and its SSE encoder. The round and the trace ID
   travel in the event's `metadata`.
4. **The API reads the log once a second** for each open stream (`EVENTS_POLL_SECONDS`), replays what is
   there, then sends what is new. No second pub/sub topic. Every fifteen quiet seconds it sends a comment
   line, so that a proxy does not cut a stream during a long model step.
5. **`RunState` decides when a run has ended, not the log.** When the state says the run is over and the log
   has no ending, the stream makes one up from the state, so a watcher always sees how the run ended.
6. **A redelivered run is another attempt in the same log**: a second "run started", then only the steps that
   had not finished. The page keeps finished steps and clears a step that was still running.
7. **`apps/web` is React + Vite + TypeScript with almost no dependencies**: the browser's own `EventSource`
   for the stream, plain CSS for the graph (seven boxes), `@ag-ui/core` for the event type names. All logic
   is in pure functions (`run.ts`, `result.ts`) with Vitest tests. Model output is rendered as text only.
8. **The page calls `/api` on its own address** and Vite's dev server passes it on, so the API has no
   cross-origin rules. Hosting the page is Phase 3.
9. **The stream is kept out of the traces**: its requests are not traced and its reads use a client without
   instrumentation, or one open page would add two spans a second.
10. **The web app has its own CI job** (`npm ci`, type check, tests, build) and Dependabot entry.

## Alternatives considered

| Option | Why not |
| --- | --- |
| The Worker publishes events to a second pub/sub topic and the API pushes them | Instant, but a page opened late misses what was sent before, so the events must be stored anyway; and the API would need a subscription and a fan-out in memory |
| Emit AG-UI events in the Worker | Puts a front-end protocol into the workflow; the workflow should not know who watches |
| WebSocket instead of SSE | Two-way, which is not needed; SSE is plain HTTP. The page does not reconnect a broken stream: a reload replays the run |
| React Flow for the graph (the blueprint's stretch goal) | A large dependency for seven boxes in a row |
| An AG-UI client library in the page | The page needs five event types; `EventSource` and forty lines do it |
| Token counts and cost per step in the page | They are in the trace; bringing them into events is a later story |

## Consequences

- Good: seen live on 11 Oct: 20 events of one run arrived at the browser's address as they were recorded,
  from "run started" to "run finished", all with the run's trace ID.
- Good: a reloaded page shows the whole run again; nothing depends on having been connected.
- Cost: up to a second of delay, and one or two reads of the state store a second for each open page. The
  sidecar traces those reads, so its spans still show up while a page is open.
- Cost: two sidecar calls for every event the Worker records, about forty a run.
- Cost: event logs are never deleted, like checkpoints.
- Cost: a second ecosystem to keep current: Node.js, a lock file, its own checks.
- Cost: no sign-in: anyone who can reach the API and knows a run ID can watch the run, and can open any
  number of streams, each costing a read a second for up to fifteen quiet minutes. Acceptable while local.
- Cost: the page's list of steps and its reading of the result are hand copies of the Python side;
  nothing fails when they drift.
- Cost: the trace link assumes the Aspire Dashboard's address format; another back end needs
  `VITE_TRACE_URL`.
- Reverse: the `RunEventLog` port hides where events are kept; the page reads AG-UI and could be replaced by
  any AG-UI client.
