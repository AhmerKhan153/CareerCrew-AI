"""What the Worker does with one run. Depends only on ports, so it runs without Dapr or a model."""

import logging
from collections.abc import Awaitable

from careercrew_agents import (
    CheckpointStorage,
    Critic,
    Exporter,
    Matcher,
    Profiler,
    Reader,
    Tailor,
    default_steps,
    in_memory_checkpoints,
    record,
    resume_tailoring,
    run_tailoring,
)
from careercrew_contracts import (
    ApprovalDecision,
    ApprovalRequest,
    RunEventType,
    RunRequest,
    RunState,
    RunStatus,
)
from careercrew_ports import (
    ChatModelError,
    Coach,
    DocumentReadError,
    EmbeddingError,
    FileStoreError,
    ResumeStoreError,
    ResumeToolsError,
    RunEventLog,
    RunStateStore,
    SafetyCheck,
    SafetyCheckError,
)
from careercrew_telemetry import Tracer

logger = logging.getLogger(__name__)

_FINISHED = frozenset({RunStatus.SUCCEEDED, RunStatus.FAILED})
_LOST = "The run can no longer be continued; start it again."

# A run a repeated delivery must leave alone: it is over, or it waits for its owner.
_SETTLED = _FINISHED | {RunStatus.WAITING_FOR_APPROVAL}

# What a step raises when the run cannot go on. Their messages are written by the adapters and
# never quote a posting, a resume or an address, so they are safe to save and show.
_RUN_FAILURES = (
    ChatModelError,
    SafetyCheckError,
    DocumentReadError,
    EmbeddingError,
    FileStoreError,
    ResumeStoreError,
    ResumeToolsError,
)


async def process_run(
    request: RunRequest,
    safety: SafetyCheck,
    reader: Reader,
    profiler: Profiler,
    matcher: Matcher,
    tailor: Tailor,
    critic: Critic,
    coach: Coach,
    run_states: RunStateStore,
    checkpoints: CheckpointStorage | None = None,
    tracer: Tracer | None = None,
    events: RunEventLog | None = None,
    exporter: Exporter | None = None,
) -> None:
    """Run the tailoring workflow for the run and save the outcome.

    The outcome is a result (`succeeded`), a question for the run's owner
    (`waiting_for_approval`, with the `ApprovalRequest` as the state's result) or a failure.

    `checkpoints` holds this run's checkpoints only. A run that was interrupted continues from
    its last one; without `checkpoints` they are kept in memory and nothing can be resumed.

    A step that cannot do its work (a model call, the safety check, reading, storing or
    searching the resume) is saved as `failed` with the reason. A `RunStateError` or
    `CheckpointStoreError` is raised to the caller, who asks for the message again; a run that
    already finished, or that waits for its owner, is then skipped.
    """
    run_id = request.run_id
    existing = await run_states.get(run_id)
    if existing is not None and existing.status in _SETTLED:
        logger.info("Run %s already %s; skipping the repeated delivery", run_id, existing.status)
        return
    steps = default_steps(
        safety, reader, profiler, matcher, tailor, critic, coach, tracer, events, exporter
    )
    storage = checkpoints or in_memory_checkpoints()
    await record(events, run_id, RunEventType.RUN_STARTED)
    await _drive(run_id, run_tailoring(request, steps, storage), run_states, events)


async def process_decision(
    decision: ApprovalDecision,
    safety: SafetyCheck,
    reader: Reader,
    profiler: Profiler,
    matcher: Matcher,
    tailor: Tailor,
    critic: Critic,
    coach: Coach,
    run_states: RunStateStore,
    checkpoints: CheckpointStorage | None = None,
    tracer: Tracer | None = None,
    events: RunEventLog | None = None,
    exporter: Exporter | None = None,
) -> None:
    """Go on with a waiting run now that its owner has decided, and save the outcome.

    A decision on a run that is unknown or already finished is skipped. Failures are handled
    as in `process_run`.
    """
    run_id = decision.run_id
    existing = await run_states.get(run_id)
    if existing is None or existing.status in _FINISHED:
        logger.info("Run %s is not waiting for a decision; skipping it", run_id)
        return
    steps = default_steps(
        safety, reader, profiler, matcher, tailor, critic, coach, tracer, events, exporter
    )
    storage = checkpoints or in_memory_checkpoints()
    await _drive(run_id, resume_tailoring(decision, steps, storage), run_states, events)


async def _drive(
    run_id: str,
    work: Awaitable[str | ApprovalRequest],
    run_states: RunStateStore,
    events: RunEventLog | None,
) -> None:
    """Mark the run as running, let the workflow work, and save how it came out."""
    try:
        await run_states.save(RunState(run_id=run_id, status=RunStatus.RUNNING))
    except BaseException:
        _never_started(work)
        raise
    try:
        outcome = await work
    except _RUN_FAILURES as exc:
        logger.warning("Run %s failed: %s", run_id, exc)
        await run_states.save(RunState(run_id=run_id, status=RunStatus.FAILED, error=str(exc)))
        # The reason is the adapter's own wording, the same that is saved as the run's error.
        await record(events, run_id, RunEventType.RUN_ERROR, detail=str(exc)[:120])
        return
    except LookupError:
        # A decision for a run whose checkpoint is gone or belongs to an older version of the
        # workflow. The run's request is gone too, so it cannot start again by itself.
        logger.warning("Run %s cannot be continued: it has no usable checkpoint", run_id)
        await run_states.save(RunState(run_id=run_id, status=RunStatus.FAILED, error=_LOST))
        await record(events, run_id, RunEventType.RUN_ERROR, detail=_LOST)
        return
    if isinstance(outcome, ApprovalRequest):
        # The question is the state's result while the run waits: what the owner is shown.
        waiting = RunState(
            run_id=run_id, status=RunStatus.WAITING_FOR_APPROVAL, result=outcome.model_dump_json()
        )
        await run_states.save(waiting)
        await record(events, run_id, RunEventType.APPROVAL_REQUESTED)
        return
    await run_states.save(RunState(run_id=run_id, status=RunStatus.SUCCEEDED, result=outcome))
    await record(events, run_id, RunEventType.RUN_FINISHED)


def _never_started(work: Awaitable[object]) -> None:
    """Close work that will not be awaited, so Python does not warn about it."""
    close = getattr(work, "close", None)
    if callable(close):
        close()
