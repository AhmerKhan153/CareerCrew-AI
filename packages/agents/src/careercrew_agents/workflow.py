"""The tailoring workflow: Reader → Profile → Match → Tailor ⇄ Critic → Approve → Export → Coach.

Agent Framework saves a checkpoint after every step. `run_tailoring` continues from the run's
latest checkpoint when there is one, so a run that was interrupted does not start again.

The Approve step asks the run's owner a question and the workflow stops there, with the
question in its checkpoint. `run_tailoring` then returns the `ApprovalRequest` instead of a
result, and `resume_tailoring` goes on from that checkpoint once there is a decision.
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
    ApprovalDecision,
    ApprovalRequest,
    ApprovedResume,
    CriticVerdict,
    ExportedResume,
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
    ApprovalRequest,
    ApprovalDecision,
    ApprovedResume,
    ExportedResume,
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
        .add_edge(steps.approve, steps.export)
        .add_edge(steps.export, steps.coach)
        .build()
    )


async def run_tailoring(
    request: RunRequest, steps: Steps, checkpoints: CheckpointStorage
) -> str | ApprovalRequest:
    """Run the workflow for `request` until it ends or has a question for the run's owner.

    Returns the result, or the `ApprovalRequest` the run now waits on. A run that already
    waits returns its request again without doing any work.

    `checkpoints` must hold this run's checkpoints only. A run with a usable checkpoint
    continues from it; one whose checkpoint is missing, not valid or from another workflow
    starts again. Raises `CheckpointStoreError` when the store cannot be reached; whatever a
    step raises (a `ChatModelError`, say) is passed on unchanged.
    """
    run_id = request.run_id
    workflow = build_workflow(steps, checkpoints)
    latest = await _usable_checkpoint(run_id, workflow, checkpoints)
    if latest is not None:
        waiting = _waiting_on(latest)
        if waiting is not None:
            logger.info("Run %s still waits for its owner's decision", run_id)
            return waiting[1]
        saved = latest.state.get(RESULT_KEY)
        if not latest.messages and isinstance(saved, str):
            logger.info("Run %s: every step had finished; using the saved result", run_id)
            return saved
        logger.info("Run %s: resuming from the checkpoint %s", run_id, _position(latest))
        try:
            return _outcome(await workflow.run(checkpoint_id=latest.checkpoint_id))
        except CheckpointStoreError:
            raise
        except WorkflowCheckpointException as exc:
            # The message may come from the framework; ours never quote stored values.
            logger.warning("Run %s: could not resume (%s); starting again", run_id, exc)
    return _outcome(await workflow.run(request))


async def resume_tailoring(
    decision: ApprovalDecision, steps: Steps, checkpoints: CheckpointStorage
) -> str | ApprovalRequest:
    """Go on with a waiting run now that its owner has decided.

    A decision that is delivered again, after the run went on with it, changes nothing: the
    run continues from wherever its last checkpoint is. Raises `LookupError` when the run has
    no checkpoint to go on from, and what `run_tailoring` raises.
    """
    run_id = decision.run_id
    workflow = build_workflow(steps, checkpoints)
    latest = await _usable_checkpoint(run_id, workflow, checkpoints)
    if latest is None:
        raise LookupError(f"Run {run_id} has no checkpoint to go on from")
    waiting = _waiting_on(latest)
    if waiting is not None:
        logger.info("Run %s: going on with its owner's decision", run_id)
        return _outcome(
            await workflow.run(responses={waiting[0]: decision}, checkpoint_id=latest.checkpoint_id)
        )
    saved = latest.state.get(RESULT_KEY)
    if not latest.messages and isinstance(saved, str):
        return saved
    logger.info("Run %s: the decision was already taken in; resuming %s", run_id, _position(latest))
    return _outcome(await workflow.run(checkpoint_id=latest.checkpoint_id))


def _waiting_on(checkpoint: WorkflowCheckpoint) -> tuple[str, ApprovalRequest] | None:
    """The ID and the request the checkpoint's run waits on, if it waits."""
    for request_id, event in (checkpoint.pending_request_info_events or {}).items():
        if isinstance(event.data, ApprovalRequest):
            return request_id, event.data
    return None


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
    done = isinstance(latest.state.get(RESULT_KEY), str)
    if not latest.messages and not done and _waiting_on(latest) is None:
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


def _outcome(outcome: WorkflowRunResult) -> str | ApprovalRequest:
    """The run's result, or the question it stopped at."""
    outputs = outcome.get_outputs()
    if len(outputs) == 1 and isinstance(outputs[0], str):
        return outputs[0]
    asked = [event.data for event in outcome.get_request_info_events()]
    if not outputs and len(asked) == 1 and isinstance(asked[0], ApprovalRequest):
        return asked[0]
    raise RuntimeError(
        f"The workflow stopped with {len(outputs)} results and {len(asked)} questions"
    )


def _is_final(verdict: CriticVerdict) -> bool:
    return not needs_another_round(verdict)
