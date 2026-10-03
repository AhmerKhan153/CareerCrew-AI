# How we build with AI assistants

Enterprise teams get good results from AI coding assistants by treating them like a capable new teammate:
clear rules, the right context, small tasks, and review before anything merges. This is that system for CareerCrew.

## 1. Principles

- **The human owns decisions; the AI proposes.** Architecture changes go through ADRs you approve.
- **Context is engineered, not hoped for.** The repo tells the AI what it needs (below); prompts stay short.
- **Small, verifiable steps.** One issue, one branch, one pull request, green CI.
- **Trust, but verify.** Every AI-written line is reviewed and tested like a colleague's.
- **Safe by default.** The AI can't read secrets and must ask before touching the cloud.

## 2. The context layers

| Layer | File(s) | Answers | Changes |
| --- | --- | --- | --- |
| Rules | `AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md` | "How do we work here?" | Rarely |
| Scope | `docs/blueprint/` | "What are we building and why?" | Locked; changes via ADR |
| Backlog | `docs/backlog.md` | "What do I do next, and when is it done?" | Every story |
| Decisions | `docs/adr/` | "Why is it like this?" | Each new decision |
| Current state | `docs/context/project-state.md` | "Where are we now?" | After every task |
| Experience | `docs/runbooks/` | "Has this broken before?" | After every new failure |
| Truth | code + tests + CI | "What actually happens?" | Continuously |
| Live docs | MCP servers (`.mcp.json`) | "What do the official docs say today?" | — |

This is why the AI can troubleshoot well: it knows the rules, the plan, past decisions, the current state and
past failures before it touches anything.

## 3. The loop for every task

```mermaid
flowchart LR
  I[GitHub issue<br/>What / Why / Done when] --> P["/plan-issue<br/>AI proposes a plan"]
  P --> A{You approve?}
  A -- no, adjust --> P
  A -- yes --> B["/implement<br/>branch + small commits"]
  B --> C["make check<br/>lint, types, tests"]
  C --> R[reviewer subagent<br/>checks against AGENTS.md]
  R --> PR[Pull request<br/>template + CI]
  PR --> M[Merge]
  M --> S["/update-state"]
```

1. **Type `/next`.** Claude reads `docs/backlog.md`, picks the first story that isn't done, and explains it.
   You never have to remember or phrase the task. (`/story P1-04` picks a specific one.)
2. **Review the plan** it proposes: files, contracts, tests and risks. Ask questions; then approve.
3. **It implements** on a branch, commits in small steps, runs `make check`, and ticks the acceptance criteria.
4. **Review** — ask the `reviewer` subagent, then read the diff yourself. You are accountable for what merges.
5. **Pull request** — the template asks how AI was used and what you verified; CI must pass.
6. **`/update-state`** — the AI updates `project-state.md`, so the next session starts with full context.

## 4. Guardrails already configured

- `.claude/settings.json`: secrets unreadable; `azd up`, deployments and `git push` always ask; destructive commands denied.
- Hook: Python files are formatted and lint-fixed automatically after every AI edit.
- CI: lint, types, tests and secret scanning on every pull request. Branch protection on `main` (set in GitHub).
- Pre-commit: the same checks run locally before each commit.

## 5. When something breaks

Use `/troubleshoot <symptom>`. It follows the protocol in `AGENTS.md` §8: reproduce → runbook → evidence
(tests, `docker compose logs`, Dapr logs, the trace by run ID) → hypothesis → smallest fix → regression test →
runbook entry. Paste the exact error; never paste secrets.

## 6. Tools

| Tool | Role |
| --- | --- |
| **Claude Code** (VS Code extension + terminal) | Main builder: plans, multi-file changes, runs tests |
| **GitHub Copilot** (optional) | Inline completions; reads the same rules |
| **MCP servers** | `microsoft-learn` for current Azure docs; add GitHub and Azure MCP servers when needed |
| **WSL (Ubuntu) + Makefile** | One environment and one set of commands for you, the AI and CI |

## 7. Anti-patterns to avoid

- One giant prompt for a whole phase.
- Merging code you haven't read or run.
- Letting the AI "fix" failing tests by weakening them.
- Copying cloud keys into chat or files.
- Letting the plan drift silently — record decisions as ADRs.
