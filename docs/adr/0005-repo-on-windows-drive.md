# ADR-0005: Keep the repo on the Windows drive, enforce Linux line endings

- **Status:** Accepted
- **Date:** 2026-10-03

## Context

Development happens in WSL (Ubuntu). The owner chose to keep the repo at `/mnt/c/Users/ahmer/careercrew`
(Windows drive) rather than inside the WSL filesystem.

## Decision

Keep the repo on `/mnt/c`. Enforce LF line endings with `.gitattributes` and `.editorconfig`, and enable
file-watch polling when hot reload is slow.

## Alternatives considered

| Option | Why not (for now) |
| --- | --- |
| `~/projects/careercrew` inside WSL | Faster Docker and file watching, but the owner prefers the Windows location |

## Consequences

- Good: files are easy to reach from Windows tools.
- Cost: slower Docker bind mounts, installs and file watching; CRLF risk (mitigated).
- Reverse: `git clone` into `~/projects` inside WSL and reopen there; nothing else changes.
