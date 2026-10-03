# ADR-0006: Develop directly in WSL, without a dev container

- **Status:** Accepted
- **Date:** 2026-10-03

## Context

The blueprint suggested a dev container so every contributor has identical tools. This is a solo project already
running in WSL (Ubuntu) with Docker Desktop, and the extra layer added setup and concepts without a clear benefit.

## Decision

Develop directly in WSL. Tools (uv, make, Dapr CLI, Azure CLI) are installed once in Ubuntu. The `Makefile` gives
one set of commands for the developer, the AI assistant and CI. No `.devcontainer/`.

## Alternatives considered

| Option | Why not (for now) |
| --- | --- |
| Dev container | Best for teams and onboarding; unnecessary overhead for one developer on one machine |

## Consequences

- Good: fewer moving parts; faster start; nothing between the editor and the code.
- Cost: tool versions aren't pinned by the repo; a second machine needs the same manual installs (listed in README).
- Reverse: add a `.devcontainer/` later; nothing else changes.
