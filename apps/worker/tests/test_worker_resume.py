"""A run that is interrupted continues from its last checkpoint when it is delivered again.

The checkpoints go through the real Dapr adapter and a stand-in for the sidecar's state API, so
these tests also show that everything the steps send can be stored as JSON and read back.
"""

import asyncio
import json
import logging
from typing import Any
from urllib.parse import unquote

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from careercrew_agents import CHECKPOINT_CONTRACTS, CheckpointStorage
from careercrew_contracts import (
    CoachRequest,
    CriticVerdict,
    Importance,
    InterviewQuestions,
    JobRequirement,
    JobRequirements,
    MatchReport,
    RunRequest,
    RunResult,
    RunState,
    RunStatus,
    SafetyVerdict,
    TailoredResume,
)
from careercrew_dapr.checkpoints import DaprCheckpointStorage
from careercrew_worker.main import create_app
from careercrew_worker.processor import process_run
from careercrew_worker.settings import load_settings

POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."
RUN = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)
REQUIREMENTS = JobRequirements(
    run_id=RUN.run_id,
    role_title="Cloud AI Engineer",
    requirements=[JobRequirement(requirement="Python", importance=Importance.MUST)],
)
RESULT = RunResult(
    run_id=RUN.run_id,
    resume=TailoredResume(run_id=RUN.run_id, resume_id="resume-1", round=1),
    interview=InterviewQuestions(run_id=RUN.run_id),
).model_dump_json()
STATE_PATH = "/v1.0/state/statestore"
# One checkpoint when the run starts, then one after each step: the third is Profile's.
AFTER_PROFILE = 3


class WorkerKilled(BaseException):
    """Stands in for the process dying. Not an `Exception`: nothing may catch and handle it."""


class FakeModel:
    """Stands in for the Reader agent, the only step that calls a model."""

    def __init__(self) -> None:
        self.calls = 0

    async def extract(self, request: RunRequest) -> JobRequirements:
        self.calls += 1
        return REQUIREMENTS


class FakeSafety:
    def __init__(self) -> None:
        self.checked: list[str] = []

    async def check(self, text: str) -> SafetyVerdict:
        self.checked.append(text)
        return SafetyVerdict(flagged=False)


class FakeProfiler:
    """Stands in for reading and storing the resume; remembers the files it was asked for."""

    def __init__(self) -> None:
        self.files: list[str] = []

    async def profile(self, resume_file: str) -> str:
        self.files.append(resume_file)
        return "resume-1"


class FakeMatcher:
    """Stands in for searching the resume: every requirement is a gap."""

    async def match(self, requirements: JobRequirements, resume_id: str) -> MatchReport:
        return MatchReport(
            run_id=requirements.run_id, resume_id=resume_id, gaps=requirements.requirements
        )


class FakeTailor:
    """Stands in for rewording the resume: a draft without changes, one round after the other."""

    async def first_draft(
        self, requirements: JobRequirements, report: MatchReport
    ) -> TailoredResume:
        return TailoredResume(run_id=report.run_id, resume_id=report.resume_id, round=1)

    async def next_draft(
        self,
        requirements: JobRequirements,
        report: MatchReport,
        previous: TailoredResume,
        verdict: CriticVerdict,
    ) -> TailoredResume:
        return previous.model_copy(update={"round": previous.round + 1})


class FakeCritic:
    """Stands in for judging a draft: approves every draft from round `approve_from_round` on."""

    def __init__(self, approve_from_round: int = 1) -> None:
        self._approve_from_round = approve_from_round

    async def review(self, draft: TailoredResume) -> CriticVerdict:
        return CriticVerdict(
            run_id=draft.run_id,
            resume_id=draft.resume_id,
            round=draft.round,
            approved=draft.round >= self._approve_from_round,
        )


class FakeCoach:
    """Stands in for the Interview Coach: no questions."""

    async def questions(self, request: CoachRequest) -> InterviewQuestions:
        return InterviewQuestions(run_id=request.run_id)


class FakeStore:
    def __init__(self) -> None:
        self.saved: list[RunState] = []

    async def save(self, state: RunState) -> None:
        self.saved.append(state)

    async def get(self, run_id: str) -> RunState | None:
        return self.saved[-1] if self.saved else None


class FakeDaprState:
    """Answers like the sidecar's state API. It outlives the Worker, as Redis does.

    With `kill_after`, the Worker dies right after that many checkpoints were stored and
    added to the run's index.
    """

    def __init__(self, kill_after: int | None = None, down: bool = False) -> None:
        self.values: dict[str, Any] = {}
        self.kill_after = kill_after
        self.down = down

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if request.method == "POST":
            items = json.loads(request.content)
            for item in items:
                self.values[item["key"]] = item["value"]
            if self.kill_after is not None and items[0]["key"].startswith("checkpoints:"):
                self.kill_after -= 1
                if self.kill_after == 0:
                    raise WorkerKilled
            return httpx.Response(204)
        key = unquote(request.url.raw_path.decode().removeprefix(f"{STATE_PATH}/"))
        if key not in self.values:
            return httpx.Response(204)
        return httpx.Response(200, json=self.values[key])

    def checkpoints(self, run_id: str) -> CheckpointStorage:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self), base_url="http://dapr.test")
        return DaprCheckpointStorage(client, "statestore", run_id, CHECKPOINT_CONTRACTS)


def _worker(model: FakeModel, run_states: FakeStore, dapr: FakeDaprState) -> FastAPI:
    """A freshly started Worker; only `run_states` and `dapr` survive a restart."""
    return create_app(
        reader=model,
        safety=FakeSafety(),
        profiler=FakeProfiler(),
        matcher=FakeMatcher(),
        tailor=FakeTailor(),
        critic=FakeCritic(),
        coach=FakeCoach(),
        run_states=run_states,
        settings=load_settings({}),
        checkpoints=dapr.checkpoints,
    )


def _deliver(app: FastAPI) -> dict[str, str]:
    body = json.dumps({"specversion": "1.0", "data": RUN.model_dump(mode="json")})
    reply: dict[str, str] = TestClient(app).post("/runs", content=body).json()
    return reply


def test_a_worker_killed_mid_run_resumes_from_the_last_checkpoint_after_a_restart(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model, run_states = FakeModel(), FakeStore()
    dapr = FakeDaprState(kill_after=AFTER_PROFILE)

    with pytest.raises(WorkerKilled):
        asyncio.run(
            process_run(
                RUN,
                FakeSafety(),
                model,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                run_states,
                dapr.checkpoints(RUN.run_id),
            )
        )
    assert [state.status for state in run_states.saved] == [RunStatus.RUNNING]
    assert model.calls == 1

    # The message was never acknowledged, so the broker delivers it to the restarted Worker.
    dapr.kill_after = None
    with caplog.at_level(logging.INFO, logger="careercrew_agents.workflow"):
        reply = _deliver(_worker(model, run_states, dapr))

    assert reply == {"status": "SUCCESS"}
    assert run_states.saved[-1] == RunState(
        run_id=RUN.run_id, status=RunStatus.SUCCEEDED, result=RESULT
    )
    assert model.calls == 1
    assert "resuming from the checkpoint after profile" in caplog.text


def test_a_worker_killed_during_the_first_step_reads_the_run_back_from_the_store() -> None:
    model, run_states = FakeModel(), FakeStore()
    dapr = FakeDaprState(kill_after=1)

    with pytest.raises(WorkerKilled):
        asyncio.run(
            process_run(
                RUN,
                FakeSafety(),
                model,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                run_states,
                dapr.checkpoints(RUN.run_id),
            )
        )
    assert model.calls == 0

    dapr.kill_after = None
    assert _deliver(_worker(model, run_states, dapr)) == {"status": "SUCCESS"}
    assert run_states.saved[-1].result == RESULT
    assert model.calls == 1


def test_a_checkpoint_that_is_no_longer_valid_starts_the_run_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model, run_states = FakeModel(), FakeStore()
    dapr = FakeDaprState(kill_after=AFTER_PROFILE)
    with pytest.raises(WorkerKilled):
        asyncio.run(
            process_run(
                RUN,
                FakeSafety(),
                model,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                run_states,
                dapr.checkpoints(RUN.run_id),
            )
        )
    latest = dapr.values[f"checkpoints:{RUN.run_id}"][-1]["checkpoint_id"]
    # As if `ResumeProfile` had gained a required field since the checkpoint was saved.
    message = dapr.values[f"checkpoint:{RUN.run_id}:{latest}"]["messages"]["profile"][0]
    del message["__message__"]["data"]["value"]["resume_file"]

    dapr.kill_after = None
    with caplog.at_level(logging.WARNING, logger="careercrew_agents.workflow"):
        reply = _deliver(_worker(model, run_states, dapr))

    assert reply == {"status": "SUCCESS"}
    assert run_states.saved[-1].status is RunStatus.SUCCEEDED
    assert model.calls == 2
    assert "starting again" in caplog.text
    assert POSTING not in caplog.text


def test_every_step_leaves_a_checkpoint_in_the_state_store() -> None:
    dapr = FakeDaprState()

    assert _deliver(_worker(FakeModel(), FakeStore(), dapr)) == {"status": "SUCCESS"}

    index = dapr.values[f"checkpoints:{RUN.run_id}"]
    # The start of the run, then Reader, Profile, Match, Tailor, Critic, Approve, Export and Coach.
    assert len(index) == 9
    for entry in index:
        assert f"checkpoint:{RUN.run_id}:{entry['checkpoint_id']}" in dapr.values
    assert "__pickled__" not in json.dumps(dapr.values)


def test_a_worker_killed_after_the_last_step_still_saves_the_result() -> None:
    model, run_states = FakeModel(), FakeStore()
    dapr = FakeDaprState(kill_after=7)

    with pytest.raises(WorkerKilled):
        asyncio.run(
            process_run(
                RUN,
                FakeSafety(),
                model,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                run_states,
                dapr.checkpoints(RUN.run_id),
            )
        )

    dapr.kill_after = None
    assert _deliver(_worker(model, run_states, dapr)) == {"status": "SUCCESS"}
    assert run_states.saved[-1].result == RESULT
    assert model.calls == 1


def test_an_unreachable_checkpoint_store_asks_dapr_to_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model, run_states = FakeModel(), FakeStore()

    with caplog.at_level(logging.ERROR, logger="careercrew_worker.main"):
        reply = _deliver(_worker(model, run_states, FakeDaprState(down=True)))

    assert reply == {"status": "RETRY"}
    assert model.calls == 0
    assert run_states.saved[-1].status is RunStatus.RUNNING
    assert RUN.run_id in caplog.text
    assert POSTING not in caplog.text


def test_a_run_still_finishes_when_checkpoints_cannot_be_saved(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class ReadOnly(FakeDaprState):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                return httpx.Response(500, json={"errorCode": "ERR_STATE_SAVE"})
            return super().__call__(request)

    run_states = FakeStore()

    with caplog.at_level(logging.WARNING):
        reply = _deliver(_worker(FakeModel(), run_states, ReadOnly()))

    assert reply == {"status": "SUCCESS"}
    assert run_states.saved[-1].status is RunStatus.SUCCEEDED
    # The only sign that this run could not have been resumed.
    assert "Failed to create checkpoint" in caplog.text
    assert "ERR_STATE_SAVE" in caplog.text
