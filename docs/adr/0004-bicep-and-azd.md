# ADR-0004: Bicep and azd for infrastructure as code

- **Status:** Accepted
- **Date:** 2026-10-03

## Context

All Azure resources must be created from code, repeatably, and the owner wants to learn Bicep.

## Decision

Write infrastructure in **Bicep** under `infra/` (one module per service, parameter files per environment) and
deploy it with **azd**. Every change is checked with `what-if`; PSRule for Azure runs in CI.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Terraform / OpenTofu | Portable across clouds, but Bicep is the learning goal; kept as the documented swap |
| Portal / CLI by hand | Not repeatable or reviewable |

## Consequences

- Good: Azure-native tooling with first-class VS Code support and day-one support for new Azure features.
- Cost: Bicep only targets Azure.
- Reverse: port modules to OpenTofu if another cloud is needed.
