---
description: Diagnose a problem systematically before changing code
argument-hint: <symptom or error message>
---
Troubleshoot: $ARGUMENTS

Follow the protocol in `AGENTS.md` section 8:

1. Restate the symptom and reproduce it. Show the exact command and error.
2. Check `docs/runbooks/troubleshooting.md` for a known fix.
3. Gather evidence (read-only first): test output, `docker compose ps`, `docker compose logs <service>`,
   `dapr list`, and the trace for the run ID in the Aspire Dashboard.
4. List up to three hypotheses, most likely first, with the evidence for each. Explain the cause in detail:
   what each part involved does, what was expected to happen, and where it went differently.
5. Propose the smallest fix and a regression test. Wait for approval before changing anything outside tests.
6. After it's fixed, add a runbook entry: Symptom → Cause → Fix → Prevention.
