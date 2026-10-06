"""What the Worker does with one run. Depends only on ports, so it runs without Dapr or a model."""

import logging

from careercrew_agents import (
    MAX_POSTING_CHARS,
    CheckpointStorage,
    SummaryPrompt,
    default_steps,
    in_memory_checkpoints,
    run_tailoring,
)
from careercrew_contracts import RunRequest, RunState, RunStatus
from careercrew_ports import ChatModel, ChatModelError, RunStateStore
from careercrew_telemetry import Tracer

__all__ = ["MAX_POSTING_CHARS", "SummaryPrompt", "process_run"]

logger = logging.getLogger(__name__)

_FINISHED = frozenset({RunStatus.SUCCEEDED, RunStatus.FAILED})


async def process_run(
    request: RunRequest,
    model: ChatModel,
    run_states: RunStateStore,
    prompt: SummaryPrompt,
    checkpoints: CheckpointStorage | None = None,
    tracer: Tracer | None = None,
) -> None:
    """Run the tailoring workflow for the run and save the outcome.

    `checkpoints` holds this run's checkpoints only. A run that was interrupted continues from
    its last one; without `checkpoints` they are kept in memory and nothing can be resumed.

    A model failure is saved as `failed`. A `RunStateError` or `CheckpointStoreError` is raised to
    the caller, who asks for the message again; a run that already finished is then skipped.
    """
    run_id = request.run_id
    existing = await run_states.get(run_id)
    if existing is not None and existing.status in _FINISHED:
        logger.info("Run %s already %s; skipping the repeated delivery", run_id, existing.status)
        return

    await run_states.save(RunState(run_id=run_id, status=RunStatus.RUNNING))
    steps = default_steps(model, prompt, tracer)
    try:
        result = await run_tailoring(request, steps, checkpoints or in_memory_checkpoints())
    except ChatModelError as exc:
        logger.warning("Run %s failed: %s", run_id, exc)
        await run_states.save(RunState(run_id=run_id, status=RunStatus.FAILED, error=str(exc)))
        return
    await run_states.save(RunState(run_id=run_id, status=RunStatus.SUCCEEDED, result=result))
