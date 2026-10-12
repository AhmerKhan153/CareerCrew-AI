"""What the Worker does with one run. Depends only on ports, so it runs without Dapr or a model."""

import logging

from careercrew_agents import (
    CheckpointStorage,
    Critic,
    Matcher,
    Profiler,
    Reader,
    Tailor,
    default_steps,
    in_memory_checkpoints,
    record,
    run_tailoring,
)
from careercrew_contracts import RunEventType, RunRequest, RunState, RunStatus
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
) -> None:
    """Run the tailoring workflow for the run and save the outcome.

    `checkpoints` holds this run's checkpoints only. A run that was interrupted continues from
    its last one; without `checkpoints` they are kept in memory and nothing can be resumed.

    A step that cannot do its work (a model call, the safety check, reading, storing or
    searching the resume) is saved as `failed` with the reason. A `RunStateError` or
    `CheckpointStoreError` is raised to the caller, who asks for the message again; a run that
    already finished is then skipped.
    """
    run_id = request.run_id
    existing = await run_states.get(run_id)
    if existing is not None and existing.status in _FINISHED:
        logger.info("Run %s already %s; skipping the repeated delivery", run_id, existing.status)
        return

    await run_states.save(RunState(run_id=run_id, status=RunStatus.RUNNING))
    steps = default_steps(safety, reader, profiler, matcher, tailor, critic, coach, tracer, events)
    await record(events, run_id, RunEventType.RUN_STARTED)
    try:
        result = await run_tailoring(request, steps, checkpoints or in_memory_checkpoints())
    except _RUN_FAILURES as exc:
        logger.warning("Run %s failed: %s", run_id, exc)
        await run_states.save(RunState(run_id=run_id, status=RunStatus.FAILED, error=str(exc)))
        # The reason is the adapter's own wording, the same that is saved as the run's error.
        await record(events, run_id, RunEventType.RUN_ERROR, detail=str(exc)[:120])
        return
    await run_states.save(RunState(run_id=run_id, status=RunStatus.SUCCEEDED, result=result))
    await record(events, run_id, RunEventType.RUN_FINISHED)
