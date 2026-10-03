# CLAUDE.md

@AGENTS.md
@docs/context/project-state.md

## Claude Code specifics

- The plan is `docs/backlog.md`. When asked "what's next?", or given `/next`, pick the first story that isn't done.
- Slash commands live in `.claude/commands/`: `/next`, `/story`, `/refine-phase`, `/plan-issue`, `/implement`,
  `/troubleshoot`, `/new-adr`, `/update-state`.
- Use the `reviewer` subagent (`.claude/agents/reviewer.md`) before opening a pull request.
- Use the `microsoft-learn` MCP server (`.mcp.json`) for current Azure, Bicep and Dapr-on-Azure documentation
  instead of relying on memory.
- Permissions and hooks are in `.claude/settings.json`: Python files are auto-formatted after edits; secrets are
  unreadable; cloud-changing commands always ask first.
