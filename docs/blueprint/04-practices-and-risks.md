# Practices and risks

The habits real teams follow when building for the cloud without being locked to one, plus what could go wrong.

## Twelve practices to follow from day one

**Architecture**

1. **Ports and adapters.** Business logic talks to small interfaces you own (`DocumentReader`, `SafetyCheck`, the Dapr components); adapters do the provider-specific work.
2. **Twelve-factor settings.** Every connection comes from environment variables; no environment is special in the code.
3. **Open standards at every edge.** Containers, OpenTelemetry, OIDC, OpenAI-compatible APIs, MCP, A2A, AG-UI.
4. **Native only on purpose.** Each Azure-native choice gets a one-page decision record (ADR) saying why it's worth it and how you'd leave.

**AI**

5. **Workflow first, agents only where they help.** Code runs the pipeline; four agents at the points that need judgment.
6. **Typed outputs and prompts as code.** Models return validated schemas; prompts are files, reviewed and versioned.
7. **Evals before features ship.** Each agent comes with tests that block regressions.
8. **Untrusted text never has tools.** The Reader pattern, plus a safety check on every input.

**DevOps**

9. **Build once, promote everywhere.** One image goes local → dev → prod, unchanged.
10. **Everything as code.** Infrastructure, pipelines, dashboards, alerts and budgets.
11. **No stored secrets.** OIDC for CI, managed identities for services.
12. **Same tests against every adapter.** Contract tests prove the local and Azure backends behave the same.

## Risks

| Risk | What to do |
| --- | --- |
| **Phase 3 is packed** (all of Azure in the exam week) | You study it all in the mornings beforehand; if needed, move API Management and Static Web Apps to Phase 4 |
| **Dapr is one more thing to learn** | It's what makes the swap a YAML change; start with pub/sub only, then add state, bindings and secrets |
| **Local and cloud models behave differently** | Treat the nightly Azure evals as the truth; local runs are for speed |
| **Your own uploads can carry hidden instructions** | Run the safety check on uploads too, not just job postings |
| **Strangers spend your money on a public demo** | Rate limits and token caps in API Management; budget alerts from day one |
| **DocumentDB free-tier limits** | The free cluster pauses after 60 days unused and uses a simpler vector index; fine for this project, and the paid tiers use the same code |
| **Preview features change** | Pin versions; keep them behind your own small wrappers |
| **Laptop too slow for local models** | Use 4B models locally; Codespaces on heavy days; clone inside WSL on Windows |

**Cut first if time runs short:** the fine-tune, then AKS (keep kind), then the AI Search lab.

**Never cut:** the Critic, the live view, Dapr's portability, managed identities, and the eval gates.
