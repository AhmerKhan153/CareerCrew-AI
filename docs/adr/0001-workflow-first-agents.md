# ADR-0001: Workflow first, agents only where they earn it

- **Status:** Accepted
- **Date:** 2026-10-03

## Context

Research (Cemri et al. 2025; Google Research 2025; Tran & Kiela 2026; see `docs/blueprint/05-sources.md`) shows that
splitting a mostly sequential job across many free-roaming agents usually lowers quality and raises cost.
Verification agents and truly parallel or isolated work are the cases where agents help.

## Decision

A fixed Agent Framework workflow runs every request. LLM agents are used at four points only:
Reader (untrusted input, no tools), Tailor, Critic (verifier, different model family) and Interview Coach
(separate service over A2A). Everything else is plain code.

## Alternatives considered

| Option | Why not |
| --- | --- |
| A swarm of collaborating agents | Higher cost and error amplification; harder to test and debug |
| A single prompt for everything | No verification step; poor showcase of multi-agent patterns |

## Consequences

- Good: predictable, testable, cheap; each agent has a clear job and eval.
- Cost: less "autonomous" on paper; we explain why in the README.
- Reverse: add agents behind the same workflow if evals show a measured gain.
