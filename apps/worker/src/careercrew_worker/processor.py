"""What the Worker does with one run. Depends only on ports, so it runs without Dapr or a model."""

import logging
import re
from dataclasses import dataclass

from careercrew_contracts import RunRequest, RunState, RunStatus
from careercrew_ports import ChatModel, ChatModelError, RunStateStore

logger = logging.getLogger(__name__)

MAX_POSTING_CHARS = 20_000

_FINISHED = frozenset({RunStatus.SUCCEEDED, RunStatus.FAILED})
_POSTING_TAG = re.compile(r"<[\s/]*job_posting\s*>", re.IGNORECASE)


@dataclass(frozen=True)
class SummaryPrompt:
    """The two prompt texts around the posting: the task before it, a reminder after it."""

    system: str
    reminder: str


async def process_run(
    request: RunRequest, model: ChatModel, run_states: RunStateStore, prompt: SummaryPrompt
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
    if len(request.job_posting) > MAX_POSTING_CHARS:
        logger.info("Run %s: posting cut to %d characters for the model", run_id, MAX_POSTING_CHARS)
    try:
        result = await model.complete(
            system=prompt.system, user=_as_user_message(request.job_posting, prompt.reminder)
        )
    except ChatModelError as exc:
        logger.warning("Run %s failed: %s", run_id, exc)
        await run_states.save(RunState(run_id=run_id, status=RunStatus.FAILED, error=str(exc)))
        return
    await run_states.save(RunState(run_id=run_id, status=RunStatus.SUCCEEDED, result=result))


def _as_user_message(job_posting: str, reminder: str) -> str:
    """Wrap the untrusted posting in tags it cannot close itself, so it stays data.

    The reminder comes last: a small model tends to obey whatever it read most recently.
    """
    posting = job_posting[:MAX_POSTING_CHARS]
    # Removing a tag can join the text around it into a new one, so repeat until none is left.
    while _POSTING_TAG.search(posting):
        posting = _POSTING_TAG.sub("", posting)
    return f"<job_posting>\n{posting}\n</job_posting>\n\n{reminder}"
