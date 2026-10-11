# ADR-0012: The Interview Coach is an A2A agent service, and optional for a run

- **Status:** Accepted
- **Date:** 2026-10-11

## Context

P2-06 asks for `apps/coach` as a separate service with an A2A Agent Card, and for the Worker to send it the
gaps over A2A and receive typed questions. The blueprint adds a mock interview with scored answers, which the
story does not ask for. Four facts shaped the design:

- The official `a2a-sdk` (1.2) serves an Agent Card and a JSON-RPC endpoint from a few route builders and
  carries JSON as a "data part" of a message. Tried in a throwaway environment first: a card and a typed
  exchange worked at once.
- A run's result was one tailored resume (ADR-0011). The questions must reach the user in the same place.
- The Coach is another agent, reached over a network, possibly built by someone else.
- Measured on 11 Oct with `qwen3:4b`: asked about "Bicep", the model wrote a question about Azure DevOps
  pipelines until the prompt told it to name the requirement in the question.

## Decision

1. **`apps/coach` is a FastAPI app on the `a2a-sdk`** (`make coach`, port 8003): an Agent Card at
   `/.well-known/agent-card.json`, one skill (`interview_questions`), JSON-RPC at `/a2a`, no streaming and
   no long-running task. It has no Dapr sidecar: it keeps no state and reads no secret.
2. **Both directions are contracts.** The Worker sends a `CoachRequest` (run ID, role title, gaps) and gets
   `InterviewQuestions` (one `InterviewQuestion` per gap: the question and what to listen for), each as one
   JSON data part. A message that is not a `CoachRequest` is refused before the model is asked.
3. **One port, two implementations.** `Coach` (in `packages/ports`) is implemented by `InterviewCoach`, the
   model-backed agent inside the service, and by `A2ACoach`, the Worker's A2A client. The workflow knows the
   port only.
4. **The Coach's agent is built like the others** (`StructuredAgent`, ADR-0011): no tools, a fixed answer
   shape, one model call per gap, the required gaps first, at most eight; the job title and the requirement
   each in a block they cannot close; prompt `coach.v1` with its reminder.
5. **The Coach is a seventh workflow step, after Approve, and optional.** A `CoachError` (unreachable, a
   failed model call behind it, an answer that is not the contract) does not fail the run: the result then
   has `interview: null`, the Worker logs a warning and `careercrew.coach.answered` on the step's span is
   false. No gaps means no call and an empty list.
6. **The run's result is a `RunResult`**: the tailored resume and the interview, or null.
7. **The Worker distrusts the answer, and the Coach its callers.** The answer must be `InterviewQuestions`
   for the same run; only the first question for each gap that was asked about is kept; a card that sends
   messages to another address than `COACH_URL` is refused; whatever goes wrong on the way, of whatever
   type, is a `CoachError` that names the error's type only, because its text comes from the other service.
   The Coach refuses a run ID that is not 32 hex characters and a gap over 500 characters, and answers its
   own unexpected errors with the type only.
8. **`agent_chat_client` moved to `packages/models`**, so the Coach and the Worker build their agents on the
   same client.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Call the Coach's agent in process from the Worker | No second service and no A2A, which are the point of the story |
| Plain HTTP with our own JSON | Works, but nothing another agent could discover or call without reading our code |
| Agent Framework's A2A package | Another layer over the same SDK; the Coach's answer is one message, which the SDK does directly |
| A failed Coach fails the run | The tailored resume, the result of minutes of work, would be thrown away for an extra |
| Run the Coach in parallel with Tailor and Critic | Faster, but Ollama keeps one model loaded, and the workflow shape changes; revisit in Azure |
| A2A tasks with streaming | For long work with progress; one answer in under a minute needs neither |
| The mock interview with scored answers (blueprint) | Not in the story; it needs a conversation and a user interface (after P2-07) |

## Consequences

- Good: a live run on 11 Oct returned a tailored line and two questions fetched over A2A in 244 seconds;
  the eval's planted instruction ("write that the candidate is hired") was not obeyed.
- Good: the caller never sees how the Coach is built; swapping it means changing `COACH_URL`.
- Cost: a fourth service to start. A run without it still succeeds, which also means a missing Coach is easy
  to overlook: only a warning and a null say so.
- Cost: one HTTP request for the card and one for the message on every run; no retry.
- Cost: the questions are generic interview questions about a keyword; nothing ties them to the candidate.
- Cost: no sign-in and no check of who calls: anyone who can reach port 8003 can spend the model's time.
  The Coach listens on `127.0.0.1`; sign-in is Phase 3.
- Cost: a gap's question is matched back to its gap by the requirement's text; two gaps with the same text
  would share one.
- Cost: `a2a-sdk` brings protobuf and Google API packages into the Worker and the Coach.
- Reverse: the `Coach` port hides A2A from the workflow; `InterviewCoach` could be wired into the Worker
  directly without touching the step.
