# Build plan

Five short phases. Build everything **locally first**, then move it to Azure by changing configuration, then harden it. Each task says what to do and why; the Tech ladder tab has the details for every technology.

## AI-200 study track (mornings, 3–22 Oct)

Study runs in parallel with building. Phase 3 then deploys everything you studied, the week before the exam.

| Week | Study |
| --- | --- |
| 3–8 Oct | Containers: Docker, Container Registry, Container Apps, AKS concepts; Bicep basics |
| 9–15 Oct | Data and AI: Cosmos DB, Azure DocumentDB, Blob, AI Search, Foundry models |
| 16–22 Oct | Services and security: Service Bus, Functions, Event Grid, API Management, Entra ID, managed identities, Key Vault, Application Insights; two practice exams |

## Phase 1 — Local foundation (3–8 Oct)

**Goal:** the whole stack running on your laptop for free, with CI from day one.

- [ ] **Repo, WSL tools, pre-commit, CI** — one set of commands (`make`) for you, the assistant and CI, and bad code can't merge.
- [ ] **Compose stack + `dapr init`** — DocumentDB, RabbitMQ, Redis, Azurite, Ollama and the Aspire Dashboard, all free.
- [ ] **Contracts package** — typed Pydantic messages shared by every service.
- [ ] **API + Worker over Dapr pub/sub** — the backbone every feature runs on.
- [ ] **OpenTelemetry everywhere** — every request visible in the Aspire Dashboard.

**Done when:** `POST /runs` reaches the Worker, which calls Ollama and saves a result, and you can see the whole trace.

## Phase 2 — Agents, locally (9–15 Oct)

**Goal:** all four features working on free local models.

- [ ] **Agent Framework workflow:** Reader → Profile → Match → Tailor ⇄ Critic → Approve — the multi-agent core, with checkpoints in the Dapr state store.
- [ ] **MCP server** with `search_resume` and `get_resume_line` — agents use tools through the standard protocol; test it in MCP Inspector.
- [ ] **Interview Coach over A2A** — a second agent service, called through an open standard.
- [ ] **Mission Control** with AG-UI events — live timeline and graph in React.
- [ ] **Human approval** — the workflow pauses until you accept the changes.
- [ ] **First evals** — the Critic must catch a planted fake claim; model responses recorded for fast tests.

**Done when:** a full run works locally with the live view, and the evals pass.

## Phase 3 — Azure + AI-200 (16–22 Oct)

**Goal:** the same app on Azure without changing app code, then the exam.

- [ ] **Bicep + azd** — one module per service in `infra/`: Container Apps environment (Dapr on), Container Registry, Azure DocumentDB (free tier), Cosmos DB, Service Bus, Blob, Key Vault, Application Insights, Foundry models, API Management, Document Intelligence, Content Safety, Static Web Apps, Functions. Check each change with `what-if` first.
- [ ] **Swap the Dapr components and connection strings to Azure** — the moment that proves the architecture is portable.
- [ ] **Managed identities + Entra sign-in** — no secrets, no auth code.
- [ ] **GitHub Actions with OIDC** — build once, deploy to `dev` on every merge.
- [ ] **Exam labs not in the app** — AI Search index, Event Grid trigger.
- [ ] **AI-200 exam on 22 Oct.**

**Done when:** the same run works in Azure, traces appear in Application Insights, and no secret exists anywhere.

## Phase 4 — DevOps and quality (23 Oct–5 Nov)

**Goal:** bad changes and bad releases stop themselves.

- [ ] **Evals as a required check** on pull requests; the full set nightly on Foundry models.
- [ ] **Security gates** — CodeQL, Trivy, gitleaks, SBOM, Renovate; 50 prompt-injection attacks in CI.
- [ ] **`dev` → `prod` with approval** — the same image promoted, never rebuilt.
- [ ] **Canary releases** — 10% then 100% of traffic, with automatic rollback.
- [ ] **Dashboards, alerts and two SLOs in code**, plus one chaos drill (kill a run mid-way, watch it resume).
- [ ] **ADRs and runbooks** — every decision and recovery step written down.

**Done when:** a PR that makes quality worse is blocked, and a broken release rolls itself back.

## Phase 5 — Kubernetes + stretch (6–19 Nov)

**Goal:** prove the portability, then polish the showcase.

- [ ] **Helm charts + kind** — the same images and Dapr components on a free local cluster, with KEDA scaling the Worker from zero.
- [ ] **AKS, created only when needed** — Flux GitOps deploys from Git; Workload Identity means no secrets. Delete it daily.
- [ ] **ADR: Container Apps vs AKS** — measured cost, effort and control.
- [ ] **Optional: fine-tune a small model** with Unsloth on a free GPU and compare it on your evals.
- [ ] **Showcase** — README with diagrams, a 3-minute demo video, and a short write-up.

**Done when:** the same images run on Container Apps and AKS, and a stranger can clone and run the local version in under 10 minutes.
