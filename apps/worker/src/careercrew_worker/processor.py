"""What the Worker does with one run. Depends only on ports, so it runs without Dapr or a model."""

import logging
import re

from careercrew_contracts import RunRequest, RunState, RunStatus
from careercrew_ports import ChatModel, ChatModelError, RunStateStore

logger = logging.getLogger(__name__)

MAX_POSTING_CHARS = 20_000

_FINISHED = frozenset({RunStatus.SUCCEEDED, RunStatus.FAILED})
_POSTING_TAG = re.compile(r"</?\s*job_posting\s*>", re.IGNORECASE)


async def process_run(
    request: RunRequest, model: ChatModel, run_states: RunStateStore, prompt: str
) -> None:
    """Make one model call for the run and save the outcome.

    A model failure is saved as `failed`. A `RunStateError` is raised to the caller, who asks
    for the message again; a run that already finished is then skipped.
    """
    run_id = request.run_id
    existing = await run_states.get(run_id)
    if existing is not None and existing.status in _FINISHED:
        logger.info("Run %s already %s; skipping the repeated delivery", run_id, existing.status)
        return

    await run_states.save(RunState(run_id=run_id, status=RunStatus.RUNNING))
    try:
        result = await model.complete(system=prompt, user=_as_user_message(request.job_posting))
    except ChatModelError as exc:
        logger.warning("Run %s failed: %s", run_id, exc)
        await run_states.save(RunState(run_id=run_id, status=RunStatus.FAILED, error=str(exc)))
        return
    await run_states.save(RunState(run_id=run_id, status=RunStatus.SUCCEEDED, result=result))


def _as_user_message(job_posting: str) -> str:
    """Wrap the untrusted posting in tags it cannot close itself, so it stays data."""
    posting = _POSTING_TAG.sub("", job_posting)[:MAX_POSTING_CHARS]
    return f"<job_posting>\n{posting}\n</job_posting>"
