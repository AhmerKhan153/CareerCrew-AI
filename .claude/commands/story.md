---
description: Work on a specific backlog story by ID
argument-hint: <story id, e.g. P1-03>
---
Work on story $ARGUMENTS from `docs/backlog.md`.

1. Read the story, `docs/context/project-state.md`, and the blueprint/ADR references it lists.
2. If earlier stories it depends on are not `done`, warn me before continuing.
3. Set it to `in-progress`, explain it in plain language, and produce the plan as `/plan-issue` does.
4. Wait for approval, then follow `/implement`. When finished, tick the acceptance criteria, set the story to
   `done`, and run `/update-state`.
