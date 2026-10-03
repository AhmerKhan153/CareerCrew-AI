# How it works

Read this before building. It explains why each part is portable or Azure-native, what each box in the architecture does, and what happens in each step of a run.

## Part 1 — Portable by default, Azure where it counts

The rule real teams use: **put a standard interface in front of every outside service, and pick an Azure-native service only where it clearly beats the free options.** Your code never imports an Azure SDK directly; small adapters do, chosen by configuration.

### The decision for each part

| Part | Standard interface (portable) | Local, free | Azure | Azure-native kept? Why |
| --- | --- | --- | --- | --- |
| Hosting | OCI containers + Dapr | Docker Compose | Container Apps | Native host, no lock-in: it runs plain containers and has Dapr built in |
| Messaging | Dapr pub/sub | RabbitMQ | Service Bus | Swappable by YAML |
| Run state and checkpoints | Dapr state store | Redis | Cosmos DB (free tier) | Swappable by YAML |
| Files | Dapr binding | Azurite | Blob Storage | Swappable by YAML |
| Data and vector search | MongoDB API | DocumentDB (open source) | Azure DocumentDB (free tier) | Same open-source engine in both places, so the swap is just a connection string |
| Models | OpenAI-compatible API | Ollama | **Foundry, behind API Management** | **Yes:** best model choice, plus an AI gateway that limits and measures token use |
| Reading documents | `DocumentReader` interface | Docling | **Document Intelligence** | **Yes:** far better at columns and tables |
| AI safety | `SafetyCheck` interface | Llama Guard | **Prompt Shields / Content Safety** | **Yes:** no free option is as strong |
| Sign-in and service identity | OIDC tokens | Dev mode | **Entra ID + managed identities** | **Yes:** sign-in with no code (Container Apps built-in auth) and no secrets at all |
| Secrets | Dapr secrets | Local file | Key Vault | Swappable by YAML |
| Telemetry | OpenTelemetry | Aspire Dashboard | Application Insights | Any OpenTelemetry backend works |
| MCP server hosting | MCP Python SDK | `func start` | Azure Functions | Native host, open-source runtime that also runs in a container |
| Infrastructure | — | `bicep build`, `what-if` | **Bicep, deployed with azd** | **Yes:** Azure's own infrastructure language, and one you want to learn; OpenTofu is the portable alternative |
| Kubernetes (Phase 5) | Helm + Dapr + KEDA | kind | AKS | Proves the same images run on any cluster |

### Left out on purpose

- **Durable Functions:** Agent Framework workflows already save checkpoints and pause for approval, without Azure lock-in.
- **Event Grid:** uploads go through the API, so nothing needs to react to storage events. Covered as an exam lab instead.
- **PostgreSQL:** portable, but DocumentDB is just as portable and maps straight onto Azure's Cosmos DB family, which the exam covers.
- **Terraform:** a fine portable tool, but Bicep is the one you want to learn; OpenTofu stays as the documented swap.
- **A separate real-time service:** server-sent events over plain HTTP are enough for the live view.

### AI-200 is still fully covered

| Exam domain | Where you practice it |
| --- | --- |
| Containerized solutions | Docker, Container Apps (with Dapr), Container Registry, AKS |
| AI solutions with Azure data services | Foundry models, Cosmos DB, Azure DocumentDB with vector search, Blob; AI Search as a lab |
| Connect to and consume services | Service Bus, Azure Functions, API Management; Event Grid as a lab |
| Secure, monitor, troubleshoot | Entra ID, managed identities, Key Vault, Application Insights |

## Part 2 — The architecture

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

**How a request flows:** Mission Control calls the **API**, which saves the run and publishes a job through **Dapr pub/sub**. The **Worker** picks it up and runs the agent workflow, calling models, the document reader, the safety check and the **MCP server**'s search tools. It sends live events back through the API to the browser. At the end it calls the **Interview Coach** over **A2A**.

**Why five small services instead of one:** each teaches a different hosting pattern (web API, background worker, agent service, serverless MCP host, static site), and each can be scaled, deployed and replaced on its own.

## Part 3 — One run, step by step

```mermaid
flowchart TD
  S0["0. Start (code)<br/>API saves the run, publishes a job<br/>Dapr pub/sub: RabbitMQ / Service Bus"] --> S1
  S0 --> S2
  S1{{"1. Reader (agent, NO tools)<br/>Safety check, then extract JobRequirements<br/>Llama Guard / Prompt Shields"}} --> S3
  S2["2. Profile (code + model)<br/>Resume -> profile; each line stored as a vector<br/>Docling / Document Intelligence -> DocumentDB"] --> S3
  S3["3. Match (code)<br/>MCP tool search_resume -> MatchReport with evidence"] --> S4
  S4{{"4. Tailor (agent)<br/>Rewrites for the job, logs every change<br/>Ollama / Foundry"}} --> S5
  S5{{"5. Critic (verifier agent, other model family)<br/>Checks each changed line via MCP get_resume_line"}}
  S5 -- "rejected lines (max 3 rounds)" --> S4
  S5 -- "approved" --> S6
  S6["6. Approve and save (waits for you)<br/>Checkpoint in Dapr state; DOCX via Dapr binding"] --> S7
  S7{{"7. Interview Coach (agent, own service)<br/>called over A2A"}}
```

Every step saves a checkpoint, emits an AG-UI event (what you see live) and records an OpenTelemetry span (what you debug).

**0 · Start.** You press Tailor. The API saves the run and publishes a job, so the browser never waits on slow AI work and a crashed job is retried, not lost.

**1 · Reader (agent).** The job posting is checked for hidden instructions, then read by a model **with no tools**, which can only return a fixed list of requirements. Even a malicious posting has nothing to hijack.

**2 · Profile.** Your resume file is turned into text, then into a structured profile; each line is stored with its vector in DocumentDB so it can be searched by meaning. Done once per resume.

**3 · Match.** For each requirement, the `search_resume` MCP tool finds the lines that prove it. The result is a match report where every "met" points to real evidence.

**4 · Tailor (agent).** Rewrites the resume for this job using the job's own wording where it's true, and logs every change with its reason.

**5 · Critic (agent).** A model from a different family checks each changed line against your original, using the `get_resume_line` MCP tool. Unsupported lines go back to the Tailor, for at most 3 rounds. This is what stops invented experience.

**6 · Approve and save.** The workflow saves a checkpoint and pauses until you accept or edit the changes, then writes the DOCX to file storage.

**7 · Interview Coach (agent, separate service).** The Worker sends your gaps to the Coach over A2A. The Coach prepares questions and runs a mock interview, scoring each answer against a rubric.

**Behind every step:** a checkpoint (so a crash resumes where it stopped), a live event (so you see it), and a trace span (so you can debug it).

## Part 4 — Mission Control

```text
+--------------------------------------------------------------------------------+
| Run: Contoso, Cloud AI Engineer             Live meters: tokens, cost, time    |
+----------------------+----------------------------+----------------------------+
| RUN GRAPH            | LIVE TIMELINE (AG-UI)      | STEP INSPECTOR: Critic     |
| Reader        done   | STEP_FINISHED  Match       | Model: other family        |
| Profile       done   | STEP_STARTED   Tailor r2   | Input: draft + source      |
| Match         done   | STATE_DELTA    change log  | Output: verdict per line   |
| Tailor     round 2   | STEP_STARTED   Critic      | Tokens, cost, latency      |
| Critic     RUNNING   | TOOL_CALL_START lookup     | Prompt (PII masked)        |
| Approve     queued   | TEXT_MESSAGE_CONTENT       | [Open trace]               |
| Coach        later   |                            |                            |
+----------------------+----------------------------+----------------------------+
| DIFF REVIEW: original line | tailored line | Critic verdict + evidence         |
| [Accept] [Edit] [Reject]                                                       |
+--------------------------------------------------------------------------------+
```

- **Run graph:** each step lights up as it runs.
- **Live timeline:** every event in order, as it arrives.
- **Step inspector:** input, output, model, tokens, cost and a link to the trace.
- **Review:** original and tailored lines side by side, with accept, edit or reject.
