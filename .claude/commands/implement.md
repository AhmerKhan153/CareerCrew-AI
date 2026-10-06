---
description: Implement an approved plan on its own branch
argument-hint: <issue number>
---
Implement the approved plan for issue $ARGUMENTS.

1. Create a branch: `feat/$ARGUMENTS-<short-name>` (or `fix/`, `chore/`, `docs/`).
2. Write the tests first, then the code. Follow every rule in `AGENTS.md`.
3. Work in small, commit-sized steps, but **do not commit**. Leave every change uncommitted in the working tree
   so I can read it. After each step, stop and show me:
   - the diff for that step (`git diff`), file by file;
   - a three-line "why": what changed, why it was needed, and what simpler alternative you rejected;
   - the Conventional Commits message you propose for it.
   Then wait. I will commit it myself, or tell you to. Never run `git commit`, `git add` or `git stash` unless I
   say so in the conversation, and do not start the next step until the previous one is committed.
4. Run `make check`. Fix failures properly; never weaken or skip tests to pass.
5. Ask the `reviewer` subagent to review the uncommitted diff; address its findings.
6. Update `docs/context/project-state.md`.
7. Summarise: what changed, how it was verified, anything left or risky. Do not push; I will open the PR.
