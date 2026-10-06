import asyncio
import dataclasses
import logging

import pytest
from agent_framework import (
    Executor,
    InMemoryCheckpointStorage,
    WorkflowCheckpoint,
    WorkflowCheckpointException,
)

from careercrew_agents import (
    MAX_ROUNDS,
    WORKFLOW_NAME,
    CriticStep,
    Steps,
    SummaryPrompt,
    default_steps,
    run_tailoring,
)
from careercrew_contracts import RunRequest
from careercrew_ports import ChatModelError, CheckpointStoreError
from careercrew_telemetry import RUN_ID_ATTRIBUTE, Tracer, run_scope
from careercrew_telemetry.testing import in_memory_telemetry

POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."
PROMPT = SummaryPrompt(system="Summarise the posting.", reminder="Only summarise.")
RUN = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)
ALL_STEPS = ["step reader", "step profile", "step match", "step tailor", "step critic"]


class FakeModel:
    def __init__(self, error: ChatModelError | None = None) -> None:
        self.calls = 0
        self._error = error

    async def complete(self, *, system: str, user: str) -> str:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return "A summary."


class WorkerKilled(BaseException):
    """Stands in for the process dying. Not an `Exception`: nothing may catch and handle it."""


class KilledAfter(InMemoryCheckpointStorage):
    """Keeps checkpoints like the real store; the process dies right after the `saves`-th."""

    def __init__(self, saves: int) -> None:
        super().__init__()
        self._saves_left = saves

    async def save(self, checkpoint: WorkflowCheckpoint) -> str:
        checkpoint_id = await super().save(checkpoint)
        self._saves_left -= 1
        if self._saves_left == 0:
            raise WorkerKilled
        return checkpoint_id


# One checkpoint when the run starts, then one after each step: the third is Profile's.
AFTER_PROFILE = 3


class StoreDownError(WorkflowCheckpointException, CheckpointStoreError):
    """What an adapter raises for an outage: both the framework's error and the port's."""


class UnreachableCheckpoints(InMemoryCheckpointStorage):
    async def get_latest(self, *, workflow_name: str) -> WorkflowCheckpoint | None:
        raise StoreDownError("Could not reach Dapr: ConnectError")


class InvalidCheckpoints(InMemoryCheckpointStorage):
    """Its latest checkpoint cannot be read, as after a contract changed shape."""

    async def get_latest(self, *, workflow_name: str) -> WorkflowCheckpoint | None:
        raise WorkflowCheckpointException("A checkpoint saved for run x is not valid")


def _steps(model: FakeModel, tracer: Tracer | None = None, **replaced: Executor) -> Steps:
    return dataclasses.replace(default_steps(model, PROMPT, tracer), **replaced)


def test_a_run_visits_every_step_in_order_and_returns_the_result() -> None:
    telemetry, spans = in_memory_telemetry()
    model = FakeModel()

    async def run() -> str:
        with run_scope(RUN.run_id):
            steps = _steps(model, telemetry.tracer("test"))
            return await run_tailoring(RUN, steps, InMemoryCheckpointStorage())

    assert asyncio.run(run()) == "A summary."
    finished = spans.get_finished_spans()
    assert [span.name for span in finished] == [*ALL_STEPS, "step approve"]
    for span in finished:
        assert span.attributes is not None
        assert span.attributes[RUN_ID_ATTRIBUTE] == RUN.run_id
        assert POSTING not in span.to_json()


def test_a_rejected_draft_goes_back_to_the_tailor() -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")
    steps = _steps(FakeModel(), tracer, critic=CriticStep(approve_from_round=2, tracer=tracer))

    asyncio.run(run_tailoring(RUN, steps, InMemoryCheckpointStorage()))

    assert [span.name for span in spans.get_finished_spans()][3:] == [
        "step tailor",
        "step critic",
        "step tailor",
        "step critic",
        "step approve",
    ]


def test_the_loop_stops_after_the_last_round_even_without_approval() -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")
    steps = _steps(FakeModel(), tracer, critic=CriticStep(approve_from_round=99, tracer=tracer))

    result = asyncio.run(run_tailoring(RUN, steps, InMemoryCheckpointStorage()))

    names = [span.name for span in spans.get_finished_spans()]
    assert result == "A summary."
    assert names.count("step tailor") == names.count("step critic") == MAX_ROUNDS
    assert names[-1] == "step approve"


def test_an_interrupted_run_resumes_from_its_last_checkpoint(
    caplog: pytest.LogCaptureFixture,
) -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")
    model = FakeModel()
    checkpoints = KilledAfter(saves=AFTER_PROFILE)

    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(model, tracer), checkpoints))
    assert model.calls == 1
    spans.clear()

    with caplog.at_level(logging.INFO, logger="careercrew_agents.workflow"):
        # A restarted Worker: new step objects, the same checkpoint store.
        result = asyncio.run(run_tailoring(RUN, _steps(model, tracer), checkpoints))

    assert result == "A summary."
    assert model.calls == 1
    assert [span.name for span in spans.get_finished_spans()] == [
        "step match",
        "step tailor",
        "step critic",
        "step approve",
    ]
    assert f"Run {RUN.run_id}: resuming from the checkpoint after profile" in caplog.text


def test_a_run_whose_steps_all_finished_returns_the_saved_result() -> None:
    model = FakeModel()
    checkpoints = InMemoryCheckpointStorage()
    asyncio.run(run_tailoring(RUN, _steps(model), checkpoints))

    again = asyncio.run(run_tailoring(RUN, _steps(model), checkpoints))

    assert again == "A summary."
    assert model.calls == 1


def test_a_model_failure_is_passed_on_and_can_be_tried_again() -> None:
    checkpoints = InMemoryCheckpointStorage()
    failing = FakeModel(error=ChatModelError("Could not reach the model: APITimeoutError"))

    with pytest.raises(ChatModelError, match="APITimeoutError"):
        asyncio.run(run_tailoring(RUN, _steps(failing), checkpoints))

    working = FakeModel()
    assert asyncio.run(run_tailoring(RUN, _steps(working), checkpoints)) == "A summary."
    assert working.calls == 1


def test_an_unreachable_checkpoint_store_is_passed_on_before_any_step_runs() -> None:
    model = FakeModel()

    with pytest.raises(CheckpointStoreError, match="ConnectError"):
        asyncio.run(run_tailoring(RUN, _steps(model), UnreachableCheckpoints()))

    assert model.calls == 0


def test_a_checkpoint_that_cannot_be_read_starts_the_run_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel()

    with caplog.at_level(logging.WARNING, logger="careercrew_agents.workflow"):
        result = asyncio.run(run_tailoring(RUN, _steps(model), InvalidCheckpoints()))

    assert result == "A summary."
    assert model.calls == 1
    assert "starting again" in caplog.text


def test_a_run_killed_before_the_reader_finished_resumes_at_the_first_step(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel()
    checkpoints = KilledAfter(saves=1)
    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(model), checkpoints))
    assert model.calls == 0

    with caplog.at_level(logging.INFO, logger="careercrew_agents.workflow"):
        assert asyncio.run(run_tailoring(RUN, _steps(model), checkpoints)) == "A summary."

    assert model.calls == 1
    assert "resuming from the checkpoint at the first step" in caplog.text


def test_a_run_killed_inside_the_tailor_critic_loop_resumes_in_the_same_round() -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")
    model = FakeModel()

    def steps() -> Steps:
        return _steps(model, tracer, critic=CriticStep(approve_from_round=3, tracer=tracer))

    # Start, Reader, Profile, Match, Tailor (round 1), Critic (rejects), Tailor (round 2).
    checkpoints = KilledAfter(saves=7)
    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, steps(), checkpoints))
    spans.clear()

    assert asyncio.run(run_tailoring(RUN, steps(), checkpoints)) == "A summary."

    assert model.calls == 1
    assert [span.name for span in spans.get_finished_spans()] == [
        "step critic",
        "step tailor",
        "step critic",
        "step approve",
    ]


def test_a_step_that_finds_its_state_missing_fails_instead_of_inventing_a_result() -> None:
    checkpoints = KilledAfter(saves=AFTER_PROFILE)
    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(FakeModel()), checkpoints))
    latest = asyncio.run(checkpoints.get_latest(workflow_name=WORKFLOW_NAME))
    assert latest is not None
    del latest.state["summary"]
    asyncio.run(checkpoints.save(latest))

    with pytest.raises(RuntimeError, match="summary"):
        asyncio.run(run_tailoring(RUN, _steps(FakeModel()), checkpoints))


def test_a_checkpoint_from_a_different_workflow_shape_is_not_resumed() -> None:
    model = FakeModel()
    checkpoints = KilledAfter(saves=AFTER_PROFILE)
    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(model), checkpoints))
    latest = asyncio.run(checkpoints.get_latest(workflow_name=WORKFLOW_NAME))
    assert latest is not None
    latest.graph_signature_hash = "an-older-version-of-the-workflow"
    asyncio.run(checkpoints.save(latest))

    assert asyncio.run(run_tailoring(RUN, _steps(model), checkpoints)) == "A summary."
    assert model.calls == 2
