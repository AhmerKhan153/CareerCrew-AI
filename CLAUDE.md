# CLAUDE.md

@AGENTS.md
@docs/context/project-state.md
@docs/context/dotnet-map.md

## How to explain things to me (mandatory)

I am an experienced .NET developer, new to Python, cloud-native tooling and AI-assisted coding.

- **Every plan, issue, error explanation and new concept must include its .NET equivalent**, using
  `docs/context/dotnet-map.md` ("this is like a `.csproj`", "this is the `interface` + DI registration").
- When there is no clean .NET equivalent, say so and explain the difference in one or two sentences.
- For each new file in a plan, say what the comparable file or class would be in an ASP.NET Core solution.
- When showing unfamiliar Python syntax for the first time, add a one-line "in C# this would be..." note.
- Keep it short: one comparison per concept, not a tutorial. Add new mappings to `dotnet-map.md` as they come up.
- This applies to explanations only. Code, comments, commit messages and docs stay idiomatic Python.

## Claude Code specifics

- The plan is `docs/backlog.md`. When asked "what's next?", or given `/next`, pick the first story that isn't done.
- Slash commands live in `.claude/commands/`: `/next`, `/story`, `/refine-phase`, `/plan-issue`, `/implement`,
  `/troubleshoot`, `/new-adr`, `/update-state`.
- Use the `reviewer` subagent (`.claude/agents/reviewer.md`) before opening a pull request.
- Use the `microsoft-learn` MCP server (`.mcp.json`) for current Azure, Bicep and Dapr-on-Azure documentation
  instead of relying on memory.
- Permissions and hooks are in `.claude/settings.json`: Python files are auto-formatted after edits; secrets are
  unreadable; cloud-changing commands always ask first.
