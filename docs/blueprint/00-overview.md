# CareerCrew — Project Blueprint

Oct 1, 2026 · @Ahmer

CareerCrew is a small app with a big job: it's a hands-on lab for Azure, open-source tools, AI agents and DevOps. The app is deliberately simple: it tailors a resume to a job posting with AI agents you can watch working. That gives every technology a real reason to be there.

## What it is, and what it isn't

- **It is** a learning and portfolio project: one small, realistic app that exercises cloud, AI and DevOps end to end, and gets you through AI-200.
- **It isn't** a product. No billing, growth features or polish for customers. Every hour goes into engineering skills.
- **It's cloud-agnostic by design.** The app only talks to standard interfaces. Free open-source tools sit behind them on your laptop, Azure services in the cloud, and the same containers run in both.

## Four features, each chosen to teach something

| Feature | What it does | What it teaches |
| --- | --- | --- |
| **Tailor a resume** | Four AI agents read a job, match your resume, rewrite it, and check every claim | Multi-agent workflows, MCP tools, vector search, prompt-injection defense, human approval |
| **Watch it live** | Every step appears as it happens, with model, tokens, cost and a trace link | AG-UI event streaming, OpenTelemetry, observability |
| **Practice an interview** | A separate Coach agent quizzes you on your gaps | A2A between independent agent services |
| **Use it from any AI tool** | Claude or VS Code can call CareerCrew's tools directly | Building and hosting an MCP server |

## The architecture in one picture

```mermaid
flowchart LR
  subgraph APP["Your app - same container images everywhere"]
    UI["Mission Control<br/>React + AG-UI client"]
    API["API<br/>FastAPI, live event stream"]
    W["Worker<br/>Agent Framework workflow<br/>Reader / Tailor / Critic agents"]
    COACH["Interview Coach<br/>agent service over A2A"]
    MCP["MCP server<br/>resume search tools"]
  end
  subgraph PORTS["Standard interface -> local (free) | Azure"]
    H["Hosting: OCI containers + Dapr<br/>Docker Compose | Container Apps"]
    M["Messaging: Dapr pub/sub<br/>RabbitMQ | Service Bus"]
    S["Run state: Dapr state store<br/>Redis | Cosmos DB"]
    F["Files: Dapr binding<br/>Azurite | Blob Storage"]
    D["Data + vectors: MongoDB API<br/>DocumentDB | Azure DocumentDB"]
    LLM["Models: OpenAI-compatible API<br/>Ollama | Foundry via APIM (Azure-native)"]
    DOC["Documents: DocumentReader port<br/>Docling | Document Intelligence (Azure-native)"]
    SAFE["AI safety: SafetyCheck port<br/>Llama Guard | Prompt Shields (Azure-native)"]
    ID["Sign-in + identity: OIDC<br/>Dev mode | Entra ID + managed identity (Azure-native)"]
    SEC["Secrets: Dapr secrets<br/>Local file | Key Vault"]
    OT["Telemetry: OpenTelemetry<br/>Aspire Dashboard | Application Insights"]
  end
  APP --> PORTS
```

Identical everywhere: Agent Framework workflows, MCP tools, A2A agents, AG-UI live events.

Your app (left) only talks to the standard interfaces in the middle. On your laptop, free open-source tools sit behind them; in Azure, managed services do. Switching is a configuration change, not a code change. The blue boxes are the few Azure-native services kept on purpose, because nothing free comes close.

## Roadmap

```mermaid
gantt
  title CareerCrew roadmap (AI-200 exam on 22 Oct)
  dateFormat YYYY-MM-DD
  section Build
  Phase 1 Local foundation       :p1, 2026-10-03, 2026-10-08
  Phase 2 Agents, locally        :p2, 2026-10-09, 2026-10-15
  Phase 3 Azure + AI-200         :crit, p3, 2026-10-16, 2026-10-22
  Phase 4 DevOps and quality     :p4, 2026-10-23, 2026-11-05
  Phase 5 Kubernetes + stretch   :p5, 2026-11-06, 2026-11-19
```

| Phase | Dates | You end up with |
| --- | --- | --- |
| 1 · Local foundation | 3–8 Oct | Repo, CI, and the whole stack running free on your laptop |
| 2 · Agents, locally | 9–15 Oct | All four features working locally on free models |
| 3 · Azure + AI-200 | 16–22 Oct | The same app on Azure by changing configuration; exam on 22 Oct |
| 4 · DevOps and quality | 23 Oct–5 Nov | Evals, security scans, safe releases, dashboards |
| 5 · Kubernetes + stretch | 6–19 Nov | The same images on AKS with GitOps; optional small-model fine-tune |

**Cost:** about $0–15 a month on Azure plus $5–20 of model usage while building. Most services run in free tiers or scale to zero.

## Contents

| Tab | What's inside |
| --- | --- |
| 1 · How it works | Why each part is portable or Azure-native, the architecture, and one run step by step |
| 2 · Tech ladder: zero to hero | Every technology from zero to hero: learn it, run it locally, deploy it on Azure, then the advanced move |
| 3 · Build plan | Five phases with short, explained checklists |
| 4 · Practices and risks | The habits to follow, the main risks, and what to cut |
| 5 · Sources | Research and pages consulted |
