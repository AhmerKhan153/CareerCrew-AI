---
description: Pick up the next story from the backlog and plan it
---
Work out what to do next. I should not have to tell you.

1. Read `docs/backlog.md` and `docs/context/project-state.md`.
2. If a story is `in-progress`, continue it. Otherwise take the **first** story whose status is `todo`.
3. Before planning, check its acceptance criteria against reality (run read-only checks such as `make check`,
   `docker compose ps`, looking at the code). Tick any criterion that is already true. If all are true, mark the
   story `done`, tell me, and move to the next one.
4. Set the story to `in-progress` in `docs/backlog.md`.
5. Tell me in plain language: which story (ID and title), why it matters, and what I will have at the end.
   Explain it in .NET terms (see `docs/context/dotnet-map.md`), as CLAUDE.md requires.
6. Then produce the plan exactly as `/plan-issue` does: goal, files, contracts/ports, tests first, risks, out of scope.
7. Stop and wait for my approval. After approval, follow `/implement`; when finished, tick the acceptance criteria,
   set the story to `done`, and run `/update-state`.
