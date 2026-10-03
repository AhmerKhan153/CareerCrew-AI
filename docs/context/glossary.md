# Glossary

| Term | Meaning in CareerCrew |
| --- | --- |
| **Run** | One tailoring request: a resume + a job posting, processed by the workflow. Has a `run_id`. |
| **Workflow** | The fixed sequence of steps (Agent Framework) that processes a run, with checkpoints. |
| **Agent** | An LLM step that makes judgments: Reader, Tailor, Critic, Interview Coach. |
| **Reader** | Agent that extracts requirements from the untrusted job posting. Has no tools. |
| **Critic** | Verifier agent (different model family) that checks every changed line against the source resume. |
| **Port** | An interface the app owns (e.g. `DocumentReader`). |
| **Adapter** | A provider-specific implementation of a port (e.g. Docling or Document Intelligence). |
| **Dapr component** | YAML that binds a Dapr building block (`jobs`, `statestore`, `files`, `secrets`) to a backend. |
| **MCP** | Model Context Protocol: how agents (and Claude/VS Code) call CareerCrew's tools. |
| **A2A** | Agent2Agent protocol: how the Worker calls the Interview Coach service. |
| **AG-UI** | Event protocol streaming each step's progress to Mission Control. |
| **Eval** | An automated test of AI quality (e.g. "the Critic rejects a planted fake claim"). |
| **ADR** | Architecture Decision Record in `docs/adr/`. |
