"""The tailoring workflow: Reader → Profile → Match → Tailor ⇄ Critic → Approve.

Agent Framework saves a checkpoint after every step. `run_tailoring` continues from the run's
latest checkpoint when there is one, so a run that was interrupted does not start again.
"""

import logging

from agent_framework import (
    CheckpointStorage,
    InMemoryCheckpointStorage,
    Workflow,
    WorkflowBuilder,
    WorkflowCheckpoint,
    WorkflowCheckpointException,
)
from pydantic import BaseModel

from careercrew_agents.steps import RESULT_KEY, Steps, needs_another_round
from careercrew_contracts import (
    CriticVerdict,
    JobRequirements,
    MatchReport,
    ResumeProfile,
    RunRequest,
    TailorDraft,
)

logger = logging.getLogger(__name__)

WORKFLOW_NAME = "tailoring"

# Every message a step sends. A checkpoint store needs the list to read them back.
CHECKPOINT_CONTRACTS: tuple[type[BaseModel], ...] = (
    RunRequest,
    JobRequirements,
    ResumeProfile,
    MatchReport,
    TailorDraft,
    CriticVerdict,
)


class CheckpointError(Exception):
    """The run's checkpoints could not be read. Trying again later may work."""


def in_memory_checkpoints() -> CheckpointStorage:
    """Checkpoints that live as long as the object: for tests and evals, not for resuming."""
    return InMemoryCheckpointStorage()


def build_workflow(steps: Steps, checkpoints: CheckpointStorage) -> Workflow:
    """Wire the steps together. The Critic sends a rejected draft back to the Tailor."""
    return (
        WorkflowBuilder(
            name=WORKFLOW_NAME,
            start_executor=steps.reader,
            checkpoint_storage=checkpoints,
            output_from=[steps.approve],
        )
        .add_edge(steps.reader, steps.profile)
        .add_edge(steps.profile, steps.match)
        .add_edge(steps.match, steps.tailor)
        .add_edge(steps.tailor, steps.critic)
        .add_edge(steps.critic, steps.tailor, condition=needs_another_round)
        .add_edge(steps.critic, steps.approve, condition=_is_final)
        .build()
    )


async def run_tailoring(request: RunRequest, steps: Steps, checkpoints: CheckpointStorage) -> str:
    """Run the workflow for `request` to its end and return the result.

    `checkpoints` must hold this run's checkpoints only. Raises `CheckpointError` when they
    cannot be read; whatever a step raises (a `ChatModelError`, say) is passed on unchanged.
    """
    run_id = request.run_id
    workflow = build_workflow(steps, checkpoints)
    try:
        latest = await checkpoints.get_latest(workflow_name=WORKFLOW_NAME)
    except WorkflowCheckpointException as exc:
        raise CheckpointError(str(exc)) from exc

    if latest is not None and latest.graph_signature_hash != workflow.graph_signature_hash:
        # The steps or their wiring changed since the checkpoint was saved (a deployment).
        logger.warning("Run %s: its checkpoint is from another workflow; starting again", run_id)
        latest = None

    if latest is None:
        outcome = await workflow.run(request)
    elif not latest.messages:
        logger.info("Run %s: every step had finished; using the saved result", run_id)
        return _saved_result(latest)
    else:
        # The messages in a checkpoint are filed under the step that sent them.
        finished = ", ".join(sorted(latest.messages))
        logger.info("Run %s: resuming from the checkpoint after %s", run_id, finished)
        try:
            outcome = await workflow.run(checkpoint_id=latest.checkpoint_id)
        except WorkflowCheckpointException as exc:
            raise CheckpointError(str(exc)) from exc

    outputs = outcome.get_outputs()
    if len(outputs) != 1 or not isinstance(outputs[0], str):
        raise RuntimeError(f"The workflow ended with {len(outputs)} results instead of one")
    return outputs[0]


def _is_final(verdict: CriticVerdict) -> bool:
    return not needs_another_round(verdict)


def _saved_result(checkpoint: WorkflowCheckpoint) -> str:
    result = checkpoint.state.get(RESULT_KEY)
    if not isinstance(result, str):
        raise CheckpointError("The last checkpoint has no pending step and no result")
    return result
