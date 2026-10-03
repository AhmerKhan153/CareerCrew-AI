# ADR-0003: DocumentDB locally, Azure DocumentDB in Azure

- **Status:** Accepted
- **Date:** 2026-10-03

## Context

We need a database for profiles and resume lines with vector search, free locally, interchangeable with an
Azure Cosmos DB-family service in the cloud.

## Decision

Use **DocumentDB** (open source, MIT, Linux Foundation, MongoDB-compatible) locally and **Azure DocumentDB**
(formerly vCore-based Azure Cosmos DB for MongoDB, free tier) in Azure. Both run the same engine; code uses
`pymongo`; only the connection string changes. Run state stays in Cosmos DB (NoSQL) through Dapr.

## Alternatives considered

| Option | Why not |
| --- | --- |
| PostgreSQL + pgvector | Portable, but not in the Cosmos family and the managed Azure version isn't free long-term |
| Cosmos DB for NoSQL everywhere | No open-source engine to run locally |

## Consequences

- Good: free in both places; exam-relevant; one driver.
- Cost: the free tier pauses after 60 days unused and lacks HNSW/DiskANN indexes.
- Reverse: any MongoDB-compatible database works with the same code.
