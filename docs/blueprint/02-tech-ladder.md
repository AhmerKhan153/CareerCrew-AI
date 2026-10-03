# Tech ladder: zero to hero

Every technology in CareerCrew, climbed one rung at a time. Each one has the same four rungs, so you always know what's next:

1. **Zero:** the smallest thing to try, to learn the idea.
2. **Local:** how it runs in CareerCrew on your laptop, for free.
3. **Cloud:** the same thing deployed on Azure, with no code change.
4. **Hero:** the advanced move worth showing in an interview.

Each card also names a **portable swap**, the open-source or other-cloud option you could plug in instead.

## Agents and AI

### 1. Microsoft Agent Framework

**Used for:** the workflow and the Reader, Tailor and Critic agents.

1. **Zero:** build one agent that answers a question, then a two-step workflow.
2. **Local:** runs inside the `worker` container, using Ollama models.
3. **Cloud:** the same container on Container Apps, pointed at Foundry models.
4. **Hero:** a workflow that saves checkpoints, resumes after a crash, and pauses for your approval.

**Portable swap:** LangGraph.

### 2. MCP (Model Context Protocol)

**Used for:** the tools agents call (`search_resume`, `get_resume_line`), and letting Claude or VS Code call CareerCrew.

1. **Zero:** an MCP server with one tool; try it in MCP Inspector.
2. **Local:** the server runs with `func start`; agents connect to it over HTTP.
3. **Cloud:** hosted on Azure Functions with the MCP extension.
4. **Hero:** a remote MCP server protected by sign-in, used from Claude Desktop.

**Portable swap:** any container host; the Functions runtime itself is open source.

### 3. A2A (Agent2Agent)

**Used for:** the Worker calling the Interview Coach.

1. **Zero:** publish an Agent Card (what the agent can do) and send it one task.
2. **Local:** the Coach runs as its own container on its own port.
3. **Cloud:** its own Container App, reachable only inside the environment.
4. **Hero:** the caller never knows how the Coach is built, so it could be swapped for an agent in another language or company.

**Portable swap:** none needed; A2A is an open standard.

### 4. AG-UI

**Used for:** streaming each step's progress to Mission Control.

1. **Zero:** stream three events from Python to a web page.
2. **Local:** Worker emits events → API relays them as server-sent events → React draws them.
3. **Cloud:** exactly the same; no extra Azure service needed.
4. **Hero:** store every event, so any past run can be replayed.

**Portable swap:** none needed; open standard.

### 5. Models and the AI gateway

**Used for:** every model call, through one OpenAI-compatible client.

1. **Zero:** call Ollama with the OpenAI Python SDK.
2. **Local:** Ollama with Qwen3-4B (and a small second family for the Critic).
3. **Cloud:** Foundry models (GPT-5.4-nano/mini, plus another family for the Critic) behind API Management, which limits and measures tokens per caller. **Azure-native, kept.**
4. **Hero:** route easy tasks to cheap models and fall back to a stronger one on failure.

**Portable swap:** LiteLLM as an open-source gateway; any OpenAI-compatible provider.

### 6. Document reading

**Used for:** turning resume files into text.

1. **Zero:** extract text from one PDF.
2. **Local:** Docling.
3. **Cloud:** Document Intelligence (free tier). **Azure-native, kept** for its layout quality.
4. **Hero:** both behind one `DocumentReader` interface, passing the same tests.

**Portable swap:** Docling, Unstructured.

### 7. AI safety

**Used for:** catching hidden instructions in job postings and uploads.

1. **Zero:** write five attack examples by hand.
2. **Local:** Llama Guard on Ollama.
3. **Cloud:** Prompt Shields and Content Safety (free tier). **Azure-native, kept.**
4. **Hero:** a 50-attack test set in CI, plus the tool-less Reader design.

**Portable swap:** Llama Guard, NeMo Guardrails.

### 8. Evaluations

**Used for:** proving the agents work, and blocking changes that make them worse.

1. **Zero:** one test checking that the Critic rejects a planted fake claim.
2. **Local:** the eval set runs with pytest on Ollama, for free.
3. **Cloud:** the same set runs nightly against Foundry models, using the Azure AI Evaluation SDK for scoring.
4. **Hero:** evals as a required check on every pull request.

**Portable swap:** promptfoo, DeepEval.

### 9. Small-model fine-tuning (optional)

**Used for:** a cheap specialist model for one narrow step.

1. **Zero:** run Qwen3-4B locally.
2. **Local:** fine-tune it with Unsloth on a free Colab or Kaggle GPU; serve it with Ollama.
3. **Cloud:** optional; check hosting costs before deploying a fine-tuned model.
4. **Hero:** a published before/after comparison on your eval set.

**Portable swap:** Hugging Face TRL.

## Platform

### 10. Docker (OCI containers)

**Used for:** packaging every service.

1. **Zero:** write a Dockerfile for the API and run it.
2. **Local:** Docker Compose runs the supporting services next to your code.
3. **Cloud:** the exact same images run on Container Apps (and on AKS in Phase 5).
4. **Hero:** small, multi-stage, non-root images that pass a vulnerability scan.

**Portable swap:** Podman; any container runtime.

### 11. Dapr

**Used for:** messaging, run state, files and secrets, all through one standard API. This is what makes CareerCrew cloud-agnostic.

1. **Zero:** `dapr init`, then publish and receive one message.
2. **Local:** each service gets a Dapr sidecar (`dapr run`); component files point at local tools.
3. **Cloud:** Container Apps has Dapr built in; the same component names point at Azure services.
4. **Hero:** switch every backend by changing YAML only, proven by the same tests passing.

| Dapr building block | Local | Azure |
| --- | --- | --- |
| Pub/sub (jobs) | RabbitMQ | Service Bus |
| State store (run history, checkpoints) | Redis | Cosmos DB |
| Binding (files) | Azurite | Blob Storage |
| Secret store | Local file | Key Vault |

The swap in practice: the code always publishes to a component called `jobs`; only this file changes.

```yaml
# local: components/jobs.yaml           # Azure: same name, different type
apiVersion: dapr.io/v1alpha1             # apiVersion: dapr.io/v1alpha1
kind: Component                          # kind: Component
metadata: { name: jobs }                 # metadata: { name: jobs }
spec:                                    # spec:
  type: pubsub.rabbitmq                  #   type: pubsub.azure.servicebus.queues
  version: v1                            #   version: v1
  metadata:                              #   metadata:
    - name: connectionString             #     - name: namespaceName
      value: amqp://localhost:5672       #       value: careercrew.servicebus.windows.net
```

**Portable swap:** your own small adapters, if you'd rather not run sidecars.

### 12. DocumentDB → Azure DocumentDB

**Used for:** profiles, resume lines, and searching those lines by meaning (vector search).

**Why this one:** [DocumentDB](https://opensource.microsoft.com/blog/2025/08/25/documentdb-joins-the-linux-foundation/) is an open-source, MongoDB-compatible database (MIT license, Linux Foundation). It's the same engine that runs [Azure DocumentDB](https://learn.microsoft.com/en-us/azure/documentdb/overview), the new name for vCore-based Azure Cosmos DB for MongoDB. Your code uses the standard MongoDB driver (`pymongo`) in both places; moving to Azure changes only the connection string.

1. **Zero:** insert a few documents with `pymongo`, then run one vector search query.
2. **Local:** the DocumentDB container from the project's GitHub page.
3. **Cloud:** Azure DocumentDB on the [free tier](https://learn.microsoft.com/en-us/azure/documentdb/free-tier) (32 GB, free for the life of the account; it pauses after 60 days without use, and its vector search uses a simpler index than paid tiers).
4. **Hero:** combine a keyword filter and vector similarity in one query, and run the same contract tests against both databases.

**Portable swap:** MongoDB itself, or DocumentDB on any Kubernetes cluster using its open-source operator.

### 13. Azure Container Apps

**Used for:** hosting the API, Worker and Coach.

1. **Zero:** deploy one container with a public URL.
2. **Local:** Docker Compose and `dapr run` play its role.
3. **Cloud:** one environment with Dapr enabled; apps scale to zero when idle.
4. **Hero:** canary releases: a new revision gets 10% of traffic, then 100%, with automatic rollback.

**Portable swap:** any Kubernetes (Phase 5).

### 14. Azure Functions

**Used for:** hosting the MCP server.

1. **Zero:** an HTTP-triggered function.
2. **Local:** `func start` with Azure Functions Core Tools.
3. **Cloud:** the Flex Consumption plan (free monthly grant).
4. **Hero:** the MCP server protected by sign-in. Exam labs: an Event Grid trigger and a timer trigger.

**Portable swap:** the Functions runtime in a container on Kubernetes.

### 15. Identity and secrets

**Used for:** signing users in, letting services reach each other, and storing the few secrets left.

1. **Zero:** understand OIDC tokens; run `az login`.
2. **Local:** dev mode skips sign-in; `DefaultAzureCredential` uses your `az login`; secrets come from a local file through Dapr.
3. **Cloud:** Entra ID sign-in through Container Apps' built-in authentication (no code); managed identities for every service; Key Vault through Dapr. **Azure-native, kept.**
4. **Hero:** zero secrets anywhere: not in code, configuration or CI.

**Portable swap:** Keycloak or any OIDC provider; workload identity federation on other clouds.

### 16. OpenTelemetry

**Used for:** traces, logs and metrics from every step.

1. **Zero:** trace one HTTP request.
2. **Local:** the Aspire Dashboard shows everything at `localhost:18888`.
3. **Cloud:** Application Insights through the Azure Monitor OpenTelemetry distro.
4. **Hero:** AI-specific spans (model, tokens, cost per step) and one click from Mission Control to the trace.

**Portable swap:** Grafana + Tempo, Jaeger, Langfuse.

### 17. React + Static Web Apps

**Used for:** Mission Control.

1. **Zero:** a Vite React app with one page.
2. **Local:** `npm run dev`.
3. **Cloud:** Static Web Apps, free tier.
4. **Hero:** a live React Flow graph drawn from AG-UI events.

**Portable swap:** any static host (GitHub Pages, Cloudflare Pages).

## DevOps

### 18. Git and GitHub flow

1. **Zero:** short-lived branches and pull requests.
2. **Local:** pre-commit hooks run Ruff and gitleaks before each commit.
3. **Cloud:** branch protection, required reviews and checks on GitHub.
4. **Hero:** Conventional Commits with release-please for automatic versions and changelogs.

### 19. GitHub Actions

1. **Zero:** lint and test on every pull request.
2. **Local:** `act` runs workflows on your machine.
3. **Cloud:** OIDC login to Azure (no stored secrets); build once, deploy to dev, approve to prod.
4. **Hero:** environment protection rules and reusable workflows.

**Portable swap:** GitLab CI.

### 20. Bicep + azd

**Used for:** creating every Azure resource from code, the same way every time.

1. **Zero:** a Bicep file that creates one storage account; deploy it with `az deployment group create`.
2. **Local:** `bicep build` catches errors as you type in VS Code; `az deployment group what-if` shows exactly what would change before anything is created.
3. **Cloud:** `azd up` provisions all of CareerCrew's Azure resources from `infra/` and deploys the apps.
4. **Hero:** small reusable modules (one per service), parameter files for `dev` and `prod`, PSRule checks in CI, and the what-if output posted on every pull request.

**Portable swap:** OpenTofu or Terraform, if you ever target another cloud.

### 21. Container registry

1. **Zero:** push one image.
2. **Local:** images are built and run locally.
3. **Cloud:** Azure Container Registry during exam prep, pulled with a managed identity; GitHub Container Registry afterwards (free).
4. **Hero:** images scanned on every push.

### 22. Security scanning

1. **Zero:** run Trivy on your API image.
2. **Local:** pre-commit hooks plus Trivy.
3. **Cloud:** CodeQL, Trivy, gitleaks, a Syft SBOM and Renovate updates as required checks in GitHub.
4. **Hero:** the build fails on critical vulnerabilities, and every release ships with its SBOM.

### 23. Kubernetes

1. **Zero:** `kubectl` basics on a kind cluster.
2. **Local:** kind + Helm + Dapr + KEDA.
3. **Cloud:** AKS Free tier, created only when needed; Flux GitOps; Workload Identity.
4. **Hero:** the same images and Dapr components run on Container Apps and AKS, with a written comparison.

**Portable swap:** any Kubernetes; Argo CD instead of Flux.

## Your local stack

Dapr's own setup (`dapr init`) starts Redis. Compose starts the rest:

```yaml
services:
  documentdb: { image: ghcr.io/documentdb/documentdb/documentdb-local:latest, ports: ["10260:10260"] }  # confirm the image in the DocumentDB README
  rabbitmq:   { image: rabbitmq:management, ports: ["5672:5672", "15672:15672"] }
  azurite:    { image: mcr.microsoft.com/azure-storage/azurite, ports: ["10000:10000"] }
  aspire:     { image: mcr.microsoft.com/dotnet/aspire-dashboard:latest, ports: ["18888:18888", "4317:18889"] }
  ollama:     { image: ollama/ollama, ports: ["11434:11434"] }
```

Image tags change; confirm them when you set up.

## Day one, step by step

1. **Install** Docker Desktop (with WSL 2 on Windows), VS Code, Git, the Azure CLI, and in WSL: uv, make and the Dapr CLI.
2. **Create the repo** and open it in VS Code from WSL (`code .`).
3. **Start the stack:** `dapr init`, then `docker compose up -d`, then pull a model: `docker exec ollama ollama pull qwen3:4b`.
4. **Write the API:** FastAPI with `POST /runs` that publishes to the `jobs` Dapr component.
5. **Write the Worker:** subscribes to `jobs`, calls Ollama once, saves the result through the Dapr state store.
6. **Run both** with `dapr run`, send one request, and watch the trace in the Aspire Dashboard.
7. **Commit.** CI runs lint and tests. Azure comes later, in Phase 3.

## Cost

| Item | Approx. cost |
| --- | --- |
| Local development | $0 |
| Azure services (free tiers, scale to zero) | $0–10 a month |
| Azure DocumentDB (free tier) | $0 |
| Model usage while building | $5–20 a month |
| Container Registry, Phase 3 only | \~$3 once |
| AKS, Phase 5 only, deleted daily | \~$5–10 once |

Prices and free offers change; check the Azure pricing calculator and set a budget alert first.
