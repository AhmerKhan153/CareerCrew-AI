---
description: Implement an approved plan on its own branch
argument-hint: <issue number>
---
Implement the approved plan for issue $ARGUMENTS.

1. Create a branch: `feat/$ARGUMENTS-<short-name>` (or `fix/`, `chore/`, `docs/`).
2. Write the tests first, then the code. Follow every rule in `AGENTS.md`.
3. Commit in small steps using Conventional Commits.
4. Run `make check`. Fix failures properly; never weaken or skip tests to pass.
5. Ask the `reviewer` subagent to review the diff; address its findings.
6. Update `docs/context/project-state.md`.
7. Summarise: what changed, how it was verified, anything left or risky. Do not push; I will open the PR.
