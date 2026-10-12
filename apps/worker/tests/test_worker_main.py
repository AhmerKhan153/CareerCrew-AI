import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from careercrew_agents import (
    Reader,
    ReaderAgent,
    ResumeCritic,
    ResumeMatcher,
    ResumeProfiler,
    ResumeTailor,
)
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
from careercrew_dapr import DaprRunEventLog, DaprRunStateStore
from careercrew_dapr.checkpoints import DaprCheckpointStorage
from careercrew_ports import RunStateError, RunStateStore
from careercrew_worker.coach import A2ACoach
from careercrew_worker.main import create_app
from careercrew_worker.safety import LlamaGuardSafetyCheck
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


class FakeModel:
    """Stands in for the Reader agent, the only step that calls a model."""

    def __init__(self) -> None:
        self.calls: list[RunRequest] = []

    async def extract(self, request: RunRequest) -> JobRequirements:
        self.calls.append(request)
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
        self.states: dict[str, RunState] = {}

    async def save(self, state: RunState) -> None:
        self.states[state.run_id] = state

    async def get(self, run_id: str) -> RunState | None:
        return self.states.get(run_id)


class BrokenStore:
    async def save(self, state: RunState) -> None:
        raise RunStateError("sidecar unreachable")

    async def get(self, run_id: str) -> RunState | None:
        raise RunStateError("sidecar unreachable")


class BuggyModel:
    """Fails in a way no port promises: a bug, not a `ChatModelError`."""

    async def extract(self, request: RunRequest) -> JobRequirements:
        raise TypeError(f"unexpected reply shape for {request.job_posting}")


def _app(model: Reader, run_states: RunStateStore, env: dict[str, str] | None = None) -> FastAPI:
    """Build the app with fakes and settings that ignore the developer's own environment."""
    return create_app(
        reader=model,
        safety=FakeSafety(),
        profiler=FakeProfiler(),
        matcher=FakeMatcher(),
        tailor=FakeTailor(),
        critic=FakeCritic(),
        coach=FakeCoach(),
        run_states=run_states,
        settings=load_settings(env or {}),
    )


def _cloud_event(data: object) -> bytes:
    """What the Dapr sidecar posts to the app for one message published as JSON."""
    return json.dumps(
        {
            "specversion": "1.0",
            "type": "com.dapr.event.sent",
            "source": "api",
            "id": "5c3f9d0e-0000-4000-8000-000000000000",
            "datacontenttype": "application/json",
            "pubsubname": "jobs",
            "topic": "runs",
            "traceparent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01",
            "data": data,
        }
    ).encode()


def _deliver(client: TestClient, body: bytes) -> dict[str, str]:
    response = client.post(
        "/runs", content=body, headers={"content-type": "application/cloudevents+json"}
    )
    assert response.status_code == 200
    reply: dict[str, str] = response.json()
    return reply


def test_health_returns_ok() -> None:
    client = TestClient(_app(model=FakeModel(), run_states=FakeStore()))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_subscribes_to_runs_and_to_decisions_on_the_jobs_component() -> None:
    client = TestClient(_app(model=FakeModel(), run_states=FakeStore()))

    response = client.get("/dapr/subscribe")

    assert response.status_code == 200
    assert response.json() == [
        {"pubsubname": "jobs", "topic": "runs", "route": "/runs"},
        {"pubsubname": "jobs", "topic": "decisions", "route": "/decisions"},
    ]


def test_subscription_names_come_from_the_environment() -> None:
    env = {"DAPR_PUBSUB": "queue", "JOBS_TOPIC": "topic", "DECISIONS_TOPIC": "answers"}
    client = TestClient(_app(model=FakeModel(), run_states=FakeStore(), env=env))

    assert client.get("/dapr/subscribe").json() == [
        {"pubsubname": "queue", "topic": "topic", "route": "/runs"},
        {"pubsubname": "queue", "topic": "answers", "route": "/decisions"},
    ]


def test_a_delivered_run_is_processed_and_acknowledged() -> None:
    model, store = FakeModel(), FakeStore()
    client = TestClient(_app(model=model, run_states=store))

    reply = _deliver(client, _cloud_event(RUN.model_dump(mode="json")))

    assert reply == {"status": "SUCCESS"}
    assert store.states[RUN.run_id] == RunState(
        run_id=RUN.run_id, status=RunStatus.SUCCEEDED, result=RESULT
    )
    assert model.calls == [RUN]


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        _cloud_event({"resume_file": "resumes/me.pdf"}),
        _cloud_event({**RUN.model_dump(mode="json"), "schema_version": "2"}),
        _cloud_event("a string"),
        json.dumps(RUN.model_dump(mode="json")).encode(),
    ],
    ids=[
        "not-json",
        "not-an-object",
        "missing-field",
        "unknown-version",
        "text-data",
        "no-envelope",
    ],
)
def test_a_message_that_is_not_a_run_request_is_dropped(
    body: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    model, store = FakeModel(), FakeStore()
    client = TestClient(_app(model=model, run_states=store))

    with caplog.at_level(logging.ERROR, logger="careercrew_worker.main"):
        reply = _deliver(client, body)

    assert reply == {"status": "DROP"}
    assert model.calls == []
    assert store.states == {}
    assert "Dropping" in caplog.text
    assert POSTING not in caplog.text


def test_state_store_failure_asks_dapr_to_retry(caplog: pytest.LogCaptureFixture) -> None:
    client = TestClient(_app(model=FakeModel(), run_states=BrokenStore()))

    with caplog.at_level(logging.ERROR, logger="careercrew_worker.main"):
        reply = _deliver(client, _cloud_event(RUN.model_dump(mode="json")))

    assert reply == {"status": "RETRY"}
    assert RUN.run_id in caplog.text
    assert POSTING not in caplog.text


def test_an_unexpected_error_marks_the_run_failed_and_drops_the_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = FakeStore()
    client = TestClient(_app(model=BuggyModel(), run_states=store))

    with caplog.at_level(logging.ERROR, logger="careercrew_worker.main"):
        reply = _deliver(client, _cloud_event(RUN.model_dump(mode="json")))

    assert reply == {"status": "DROP"}
    assert store.states[RUN.run_id] == RunState(
        run_id=RUN.run_id, status=RunStatus.FAILED, error="The Worker hit an unexpected error."
    )
    assert "TypeError" in caplog.text
    assert RUN.run_id in caplog.text
    assert POSTING not in caplog.text


def test_a_failing_step_does_not_put_the_posting_in_any_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = TestClient(_app(model=BuggyModel(), run_states=FakeStore()))

    with caplog.at_level(logging.DEBUG):
        _deliver(client, _cloud_event(RUN.model_dump(mode="json")))

    assert "TypeError" in caplog.text
    assert POSTING not in caplog.text


def test_an_unexpected_error_with_the_store_down_still_answers_dapr() -> None:
    class DownAfterFirstRead(BrokenStore):
        async def get(self, run_id: str) -> RunState | None:
            return None

        async def save(self, state: RunState) -> None:
            if state.status is RunStatus.RUNNING:
                return
            raise RunStateError("sidecar unreachable")

    client = TestClient(_app(model=BuggyModel(), run_states=DownAfterFirstRead()))

    assert _deliver(client, _cloud_event(RUN.model_dump(mode="json"))) == {"status": "DROP"}


def test_default_app_wires_the_adapters_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DAPR_HTTP_PORT", "3601")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.setenv("DAPR_STATESTORE", "state")
    monkeypatch.setenv("MODEL_BASE_URL", "http://model.test/v1")
    monkeypatch.setenv("MODEL_READER", "some-model")
    monkeypatch.setenv("MODEL_SAFETY", "some-guard")
    monkeypatch.setenv("MODEL_TAILOR", "some-tailor")
    monkeypatch.setenv("MODEL_CRITIC", "another-family")
    app = create_app()

    with TestClient(app):
        run_states = app.state.run_states
        reader = app.state.reader
        safety = app.state.safety
        profiler = app.state.profiler
        matcher = app.state.matcher
        tailor = app.state.tailor
        critic = app.state.critic
        coach = app.state.coach
        events = app.state.events
        checkpoints = app.state.checkpoints(RUN.run_id)

    assert isinstance(checkpoints, DaprCheckpointStorage)
    assert isinstance(run_states, DaprRunStateStore)
    assert run_states.url == "http://127.0.0.1:3601/v1.0/state/state"
    assert isinstance(reader, ReaderAgent)
    assert reader.tools == []
    assert reader.model.name == "some-model"
    assert reader.model.server_address == "model.test"
    assert isinstance(safety, LlamaGuardSafetyCheck)
    assert safety.name == "some-guard"
    # Nothing connects to the resume store until a run needs it, so no sidecar is needed here.
    assert isinstance(profiler, ResumeProfiler)
    # Nor to the MCP server until a run reaches the Match step.
    assert isinstance(matcher, ResumeMatcher)
    assert isinstance(tailor, ResumeTailor)
    assert isinstance(critic, ResumeCritic)
    # Nor to the Interview Coach until a run reaches its last step.
    assert isinstance(coach, A2ACoach)
    assert isinstance(events, DaprRunEventLog)
    # Each agent gets its own model: the Critic's must not be the Tailor's.
    assert (reader.model.name, tailor.model.name, critic.model.name) == (
        "some-model",
        "some-tailor",
        "another-family",
    )


def test_the_default_app_prints_info_lines_from_its_own_packages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    names = ("careercrew_agents", "careercrew_dapr", "careercrew_worker")
    for name in names:
        monkeypatch.setattr(logging.getLogger(name), "handlers", [])
        monkeypatch.setattr(logging.getLogger(name), "level", logging.NOTSET)

    for _ in range(2):  # a second start-up must not print every line twice
        with TestClient(create_app(settings=load_settings({}))):
            pass

    for name in names:
        assert logging.getLogger(f"{name}.workflow").isEnabledFor(logging.INFO)
        assert len(logging.getLogger(name).handlers) == 1


def test_passing_only_one_dependency_is_a_mistake() -> None:
    with pytest.raises(ValueError, match="all of"):
        create_app(reader=FakeModel())
    with pytest.raises(ValueError, match="all of"):
        create_app(reader=FakeModel(), safety=FakeSafety())


def test_a_delivered_decision_that_is_not_one_is_dropped_and_an_unknown_run_skipped() -> None:
    store = FakeStore()
    client = TestClient(_app(model=FakeModel(), run_states=store))
    decision = {"run_id": RUN.run_id, "rejected_lines": []}

    garbage = client.post("/decisions", content=json.dumps({"data": {"run_id": "nope"}}))
    unknown = client.post("/decisions", content=json.dumps({"data": decision}))

    assert garbage.json() == {"status": "DROP"}
    # Nobody knows this run: nothing to go on with, and nothing to deliver again.
    assert unknown.json() == {"status": "SUCCESS"}
    assert store.states == {}
