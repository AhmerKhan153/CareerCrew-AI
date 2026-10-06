# ADR-0008: A tool-less Reader agent, with Llama Guard as a warning light

- **Status:** Accepted
- **Date:** 2026-10-07

## Context

The job posting is untrusted text and may carry instructions aimed at the model ("prompt injection"). P2-02
asks for a `SafetyCheck` port with a local Llama Guard adapter and a Reader agent that has no tools and returns
only `JobRequirements`. Three facts shaped the design:

- Llama Guard classifies harmful content (violence, hate, ...). Its stock template on Ollama has thirteen fixed
  categories, none about prompt injection, and a caller cannot change them through the OpenAI-compatible API.
- Measured on 7 Oct with five hand-written attacks: the 1b model answers `safe` to everything, whatever the
  policy says. The 8b model with our own policy flags two of the five and none of three clean postings.
- `qwen3:4b` "thinks" before answering: one Reader call took 532 seconds with thinking and 13 seconds without,
  and the answer without thinking was the better one.

## Decision

1. **The Reader is an Agent Framework `Agent` with no tools**, built on the framework's
   `OpenAIChatCompletionClient` (new dependency `agent-framework-openai`, Worker only). Its answer must fit a
   JSON schema (`ReaderOutput`: a title and at most 40 short requirements). The code turns that into
   `JobRequirements` and adds the run ID itself. An answer outside the schema is asked for once more, then the
   run fails.
2. **The `ChatModel` port is removed.** The framework's chat client protocol is the interface now; our own
   `ChatModelError` stays as the one error for "the model call failed".
3. **One OpenAI-compatible client for everything.** The Worker opens one `AsyncOpenAI` client; the Reader's
   chat client and the safety adapter both use it. The safety adapter does not call Ollama's native API.
4. **The safety policy lives in a model, not in the call.** `models/careercrew-guard.Modelfile` builds
   `careercrew-guard` from `llama-guard3:8b` with a template that holds our categories (instruction override,
   fake system message, role change, message to an AI, output manipulation). `make models` builds it.
5. **A flag is a warning, not a refusal.** A flagged posting is still read. The verdict goes into the workflow
   state (so into the checkpoint), a `WARNING` log line and the `careercrew.safety.flagged` attribute of a
   `safety check` span. The defence is the Reader's shape: no tools, a fixed output, a server-side run ID.
6. **A check that cannot be made fails the run.** An unreachable or confused safety model is a
   `SafetyCheckError`; the posting is then not read and the run is saved as `failed`.
7. **`MODEL_REASONING_EFFORT`** is sent to the Reader's model when set. `make worker` and `make eval` default it
   to `none` for `qwen3`; leave it empty for a model that rejects the setting.
8. **Ollama keeps one model loaded** (`OLLAMA_MAX_LOADED_MODELS=1` in `compose.yaml`): the 8b safety model and
   `qwen3:4b` do not fit together in 8 GB, and Ollama then fails to load the second.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Keep our `ChatModel` port and add a JSON method | Less code, but skips Agent Framework agents, which the Tailor and Critic need too |
| Call Ollama's native `/api/generate` with a raw prompt holding the policy | A second, Ollama-only API beside the OpenAI-compatible one; the developer chose to stay on one |
| `llama-guard3:1b` (1.6 GB) | Ignores custom categories: flagged none of the five attacks |
| A general model (`phi4-mini`) as the classifier | Not what the blueprint names; would likely catch more. Worth an eval before Phase 3 |
| Block flagged postings | False alarms would stop honest runs, and a miss would still get through: blocking adds little |

## Consequences

- Good: a hijacked Reader can do nothing but return a wrong list; the eval shows all five attacks still yield
  valid requirements without the attacker's text.
- Cost: the safety check is weak at its stated job (two of five attacks). It is honest as a warning light only.
  `evals/test_reader.py` keeps the three misses as expected failures, so an improvement shows up as a surprise
  pass.
- Cost: about 5 GB more disk, and a model swap on every run (first load of the safety model took 40 to 50
  seconds; a run took 59 seconds end to end).
- Cost: the Reader's model call no longer goes through code we own; the `chat` span is wrapped around the
  agent call by hand to keep model name and token counts in the trace.
- Cost: `reasoning_effort` is not a documented option of the framework's client; it is passed through as is.
  A framework update could drop it, and the Reader would become slow again (not wrong).
- Reverse: `MODEL_SAFETY` picks the safety model; the Azure adapter (Prompt Shields) replaces the Llama Guard
  class in Phase 3 without touching the Reader step.
