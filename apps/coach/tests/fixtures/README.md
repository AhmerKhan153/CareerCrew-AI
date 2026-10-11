# Recorded model responses

Unit tests replay these files; they never call a live model (AGENTS.md §5).

- `coach_completion.json`: the reply of `qwen3:4b` to the `coach.v1` prompt (with its reminder) for the job
  title "Cloud Engineer" and the requirement "Terraform", with `reasoning_effort: none`, `seed: 0` and the
  Coach's JSON schema, recorded on 2026-10-11 from the local Ollama (`POST /v1/chat/completions`).
