---
description: Plan one issue before writing any code
argument-hint: <issue number or short title>
---
Plan issue $ARGUMENTS. Do not write or change code yet.

1. Read `AGENTS.md`, `docs/context/project-state.md`, and the parts of `docs/blueprint/` and `docs/adr/` this issue touches.
2. If $ARGUMENTS is a GitHub issue number, read it with `gh issue view $ARGUMENTS`.
3. Reply with:
   - **Goal** in one sentence, and the issue's "Done when" check.
   - **Files** to create or change, one line each on why.
   - **Contracts / ports** added or changed (and `schema_version` bumps).
   - **Tests and evals** you will write first.
   - **Risks or conflicts** with AGENTS.md or any ADR.
   - **Out of scope**: what you will deliberately not do.
4. Stop and wait for approval.
