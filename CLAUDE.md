# CLAUDE.md

@AGENTS.md
@docs/context/project-state.md

## How to explain things to me (mandatory)

I am an experienced software engineer, new to Python, cloud-native tooling and AI-assisted coding.

- **Explain in detail, on the subject's own terms.** Do not translate things into .NET, C# or ASP.NET Core, and
  do not add ".NET equivalent" notes. Explain the Python, Dapr, OpenTelemetry or Agent Framework concept itself.
- **Do not be terse.** For every plan, change, error and new concept, walk through it step by step:
  what it is, how it works underneath, why it is done this way here, and what would go wrong without it.
- Define a term the first time you use it, in full sentences. Do not assume I know a library, a tool or a
  piece of Python syntax because it is common.
- When showing unfamiliar Python syntax for the first time, explain what each part of the line does.
- Use a small concrete example (a real value, a real request, a real file in this repo) to make a point clear.
- Prefer a longer explanation I can follow to a short one I have to decode. Summaries come after the detail,
  not in place of it.
- This applies to explanations only. Code, comments, commit messages and docs stay idiomatic and concise.

## Claude Code specifics

- The plan is `docs/backlog.md`. When asked "what's next?", or given `/next`, pick the first story that isn't done.
- Slash commands live in `.claude/commands/`: `/next`, `/story`, `/refine-phase`, `/plan-issue`, `/implement`,
  `/troubleshoot`, `/new-adr`, `/update-state`.
- Use the `reviewer` subagent (`.claude/agents/reviewer.md`) before opening a pull request.
- Use the `microsoft-learn` MCP server (`.mcp.json`) for current Azure, Bicep and Dapr-on-Azure documentation
  instead of relying on memory.
- Permissions and hooks are in `.claude/settings.json`: Python files are auto-formatted after edits; secrets are
  unreadable; cloud-changing commands always ask first.
