# ADR-0007: Workflow checkpoints as JSON in the Dapr state store

- **Status:** Accepted
- **Date:** 2026-10-05

## Context

A tailoring run takes minutes and must survive a Worker restart (P2-01). Agent Framework saves a checkpoint
after every workflow step through its `CheckpointStorage` protocol, but ships only in-memory, local-file and
Cosmos DB stores. AGENTS.md §3 puts run state behind Dapr, and the file and Cosmos stores use `pickle` for any
value that is not plain JSON, which can run code when a tampered checkpoint is loaded. Checkpoints hold the
untrusted job posting.

## Decision

1. `DaprCheckpointStorage` in `packages/dapr` implements the framework's `CheckpointStorage` over the
   sidecar's HTTP state API. The framework's protocol is the port; no port of our own is added.
2. A checkpoint is stored as plain JSON. A contract (Pydantic model) is written as
   `{"__contract__": name, "value": ...}` and validated again when read; only the classes listed in
   `CHECKPOINT_CONTRACTS` can come back. Any other value is refused when saving. Nothing is pickled.
3. One storage object per run. Keys: `checkpoint:<run_id>:<checkpoint_id>` for each checkpoint and
   `checkpoints:<run_id>` for the run's index: one `{checkpoint_id, workflow_name}` entry per checkpoint, in
   save order. A state store cannot list keys, so "the latest checkpoint" is the last entry of the index.
   The checkpoint is written before the index names it; an entry whose checkpoint is gone is skipped.
4. Agent Framework is the workflow engine, not a provider SDK: `packages/agents` (steps and wiring) and
   `packages/dapr` (the store) import it. Apps reach it through `careercrew_agents`.
5. The Worker resumes from the latest checkpoint when a run is delivered again. A checkpoint that is not
   valid (a contract changed shape), or was made by a different workflow shape, is ignored with a warning and
   the run starts again. Only an unreachable store (`CheckpointStoreError`, in `packages/ports`) makes the
   Worker answer `RETRY`: a checkpoint that can never be read must not block the queue.
6. The skeleton runs Reader and Profile one after the other; the blueprint draws them in parallel. Fan out
   when the Profile step does real work (P2-03).

## Alternatives considered

| Option | Why not |
| --- | --- |
| `FileCheckpointStorage` on a volume | Not behind Dapr; a local disk does not exist on Container Apps; uses `pickle` |
| `CosmosCheckpointStorage` | An Azure SDK in app code; nothing to run locally for free; uses `pickle` |
| Dapr Workflow instead of Agent Framework workflows | Reverses ADR-0001 and the blueprint; a second workflow engine to learn |
| A `CheckpointStore` port of our own, wrapped to fit the framework | Two interfaces for one job; the framework's protocol is already small |
| One key holding all checkpoints of a run | Rewrites the whole history on every step; large values |

## Consequences

- Good: the same code keeps checkpoints in Redis locally and Cosmos DB in Azure by changing a component file.
- Good: a tampered or outdated checkpoint cannot create arbitrary objects; it fails validation.
- Cost: every message type a step sends must be a contract listed in `CHECKPOINT_CONTRACTS`, and step state must
  be JSON. A step that forgets this still runs, but its checkpoints are not saved (the framework logs
  `Failed to create checkpoint` and carries on), so that run cannot resume.
- Cost: the index is read and rewritten on every save with no concurrency check. Two Workers on the same run
  can lose an index entry; same limit as run state (no ETag yet).
- Cost: checkpoints and the index are never deleted, and the first checkpoint of a run holds the whole
  `RunRequest` (a posting of up to 5 MB). Add a TTL on the keys or a clean-up step later.
- Cost: JSON keeps values, not Python types: a `StrEnum` in step state comes back as plain text. Put typed
  values in a contract.
- Cost: renaming or moving a step class, or changing the wiring, makes older checkpoints unusable: those runs
  start again from the first step. Pending approvals (P2-08) will need a migration story.
- Cost: human-in-the-loop checkpoints (pending requests) are refused for now; P2-08 extends the codec.
- Reverse: swap the storage object in the Worker's start-up; the workflow code does not change.
