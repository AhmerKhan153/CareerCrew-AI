---
description: Break a phase of the build plan into backlog stories
argument-hint: <phase number, e.g. 3>
---
Refine Phase $ARGUMENTS into stories.

1. Read `docs/blueprint/03-build-plan.md` (Phase $ARGUMENTS), `docs/blueprint/02-tech-ladder.md`, the ADRs, and
   the current code.
2. Propose stories in the same format as `docs/backlog.md`: ID (`P$ARGUMENTS-01`...), status `todo`, a one-line
   user story, 3–5 checkable acceptance criteria, references. Each story should fit in one working session.
3. Order them so each builds on the previous; call out anything that needs my decision or costs money.
4. Show me the proposal. Only after I approve, replace the Phase $ARGUMENTS placeholder in `docs/backlog.md`.
