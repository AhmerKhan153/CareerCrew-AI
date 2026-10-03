# ADR-0002: Cloud-agnostic by ports and adapters, with Dapr for infrastructure

- **Status:** Accepted
- **Date:** 2026-10-03

## Context

The project must run free on a laptop and on Azure, and stay movable to another cloud, while still using
Azure deeply for learning and the AI-200 exam.

## Decision

- App code depends only on ports we own; adapters hold provider SDKs.
- Messaging, state, files and secrets go through Dapr components (`jobs`, `statestore`, `files`, `secrets`).
  Locally: RabbitMQ, Redis, Azurite, a local secrets file. Azure: Service Bus, Cosmos DB, Blob, Key Vault.
- Azure-native services are kept on purpose only where nothing free compares: Foundry models behind API Management,
  Document Intelligence, Prompt Shields / Content Safety, Entra ID and managed identities.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Azure SDKs directly in app code | Simplest, but locks the code to Azure and makes local runs hard |
| Hand-written adapters for every backend | More code to maintain than Dapr components |

## Consequences

- Good: backends swap by configuration; the same tests run against local and Azure.
- Cost: Dapr is one more thing to learn and run (sidecars).
- Reverse: replace Dapr calls with direct adapters behind the same ports.
