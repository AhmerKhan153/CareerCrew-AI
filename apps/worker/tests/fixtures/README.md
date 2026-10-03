# Recorded model responses

Unit tests replay these files; they never call a live model (AGENTS.md §5).

- `chat_completion.json`: the reply of `qwen3:4b` on the local Ollama (`POST /v1/chat/completions`) to the
  `placeholder_summary.v1` prompt (with its reminder) and the sample posting used in the tests. Recorded on 2026-10-04.
