"""The tailoring workflow: Reader → Profile → Match → Tailor ⇄ Critic → Approve → Coach.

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
    WorkflowRunResult,
)
from pydantic import BaseModel

from careercrew_agents.steps import RESULT_KEY, Steps, needs_another_round
from careercrew_contracts import (
    CriticVerdict,
    JobRequirements,
    MatchReport,
    ResumeProfile,
    RunRequest,
    SafetyVerdict,
    TailoredResume,
)
from careercrew_ports import CheckpointStoreError

logger = logging.getLogger(__name__)

WORKFLOW_NAME = "tailoring"

# Every contract a step sends or keeps in the workflow state. A checkpoint store needs the
# list to read them back.
CHECKPOINT_CONTRACTS: tuple[type[BaseModel], ...] = (
    RunRequest,
    SafetyVerdict,
    JobRequirements,
    ResumeProfile,
    MatchReport,
    TailoredResume,
    CriticVerdict,
)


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
            output_from=[steps.coach],
        )
        .add_edge(steps.reader, steps.profile)
        .add_edge(steps.profile, steps.match)
        .add_edge(steps.match, steps.tailor)
        .add_edge(steps.tailor, steps.critic)
        .add_edge(steps.critic, steps.tailor, condition=needs_another_round)
        .add_edge(steps.critic, steps.approve, condition=_is_final)
        .add_edge(steps.approve, steps.coach)
        .build()
    )


async def run_tailoring(request: RunRequest, steps: Steps, checkpoints: CheckpointStorage) -> str:
    """Run the workflow for `request` to its end and return the result.

    `checkpoints` must hold this run's checkpoints only. A run with a usable checkpoint
    continues from it; one whose checkpoint is missing, not valid or from another workflow
    starts again. Raises `CheckpointStoreError` when the store cannot be reached; whatever a
    step raises (a `ChatModelError`, say) is passed on unchanged.
    """
    run_id = request.run_id
    workflow = build_workflow(steps, checkpoints)
    latest = await _usable_checkpoint(run_id, workflow, checkpoints)
    if latest is not None:
        saved = latest.state.get(RESULT_KEY)
        if not latest.messages and isinstance(saved, str):
            logger.info("Run %s: every step had finished; using the saved result", run_id)
            return saved
        logger.info("Run %s: resuming from the checkpoint %s", run_id, _position(latest))
        try:
            return _result(await workflow.run(checkpoint_id=latest.checkpoint_id))
        except CheckpointStoreError:
            raise
        except WorkflowCheckpointException as exc:
            # The message may come from the framework; ours never quote stored values.
            logger.warning("Run %s: could not resume (%s); starting again", run_id, exc)
    return _result(await workflow.run(request))


async def _usable_checkpoint(
    run_id: str, workflow: Workflow, checkpoints: CheckpointStorage
) -> WorkflowCheckpoint | None:
    """The run's latest checkpoint, or `None` when there is none this workflow can continue."""
    try:
        latest = await checkpoints.get_latest(workflow_name=WORKFLOW_NAME)
    except CheckpointStoreError:
        raise
    except WorkflowCheckpointException as exc:
        logger.warning("Run %s: its checkpoint cannot be used (%s); starting again", run_id, exc)
        return None
    if latest is None:
        return None
    if latest.graph_signature_hash != workflow.graph_signature_hash:
        # The steps or their wiring changed since the checkpoint was saved (a deployment).
        logger.warning("Run %s: its checkpoint is from another workflow; starting again", run_id)
        return None
    if not latest.messages and not isinstance(latest.state.get(RESULT_KEY), str):
        logger.warning(
            "Run %s: its last checkpoint has no step and no result; starting again", run_id
        )
        return None
    return latest


def _position(checkpoint: WorkflowCheckpoint) -> str:
    """Where a checkpoint is in the run. Its messages are filed under the step that sent them;
    the message that starts the run is filed under `internal:<first step>`."""
    senders = sorted(checkpoint.messages)
    if all(sender.startswith("internal:") for sender in senders):
        return "at the first step"
    return f"after {', '.join(senders)}"


def _result(outcome: WorkflowRunResult) -> str:
    outputs = outcome.get_outputs()
    if len(outputs) != 1 or not isinstance(outputs[0], str):
        raise RuntimeError(f"The workflow ended with {len(outputs)} results instead of one")
    return outputs[0]


def _is_final(verdict: CriticVerdict) -> bool:
    return not needs_another_round(verdict)
