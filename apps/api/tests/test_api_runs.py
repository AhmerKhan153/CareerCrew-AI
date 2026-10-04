import logging
import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from careercrew_api.main import create_app
from careercrew_api.publisher import DaprJobPublisher
from careercrew_api.schemas import MAX_BODY_BYTES, MAX_JOB_POSTING_CHARS
from careercrew_contracts import RunRequest, RunState, RunStatus
from careercrew_dapr import DaprRunStateStore
from careercrew_ports import JobPublishError, RunStateError

POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."
VALID_BODY = {"resume_file": "resumes/me.pdf", "job_posting": POSTING}
RUN_ID = "0123456789abcdef0123456789abcdef"


class FakePublisher:
    """Records published runs instead of calling Dapr."""

    def __init__(self) -> None:
        self.published: list[RunRequest] = []

    async def publish(self, request: RunRequest) -> None:
        self.published.append(request)


class BrokenPublisher:
    async def publish(self, request: RunRequest) -> None:
        raise JobPublishError("sidecar unreachable")


class FakeStore:
    """Keeps run states in memory and remembers every save in order."""

    def __init__(self, *states: RunState) -> None:
        self.saved: list[RunState] = []
        self._states = {state.run_id: state for state in states}

    async def save(self, state: RunState) -> None:
        self.saved.append(state)
        self._states[state.run_id] = state

    async def get(self, run_id: str) -> RunState | None:
        return self._states.get(run_id)


class BrokenStore:
    async def save(self, state: RunState) -> None:
        raise RunStateError("state store unreachable")

    async def get(self, run_id: str) -> RunState | None:
        raise RunStateError("state store unreachable")


class OrderRecorder:
    """A publisher and a store that share one log, to check which is called first."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def publish(self, request: RunRequest) -> None:
        self.calls.append("publish")

    async def save(self, state: RunState) -> None:
        self.calls.append(f"save:{state.status}")

    async def get(self, run_id: str) -> RunState | None:
        return None


def test_health_returns_ok() -> None:
    client = TestClient(create_app(publisher=FakePublisher(), run_states=FakeStore()))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_valid_run_is_accepted_and_published() -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher, run_states=FakeStore()))

    response = client.post("/runs", json=VALID_BODY)

    assert response.status_code == 202
    body = response.json()
    assert body["schema_version"] == "1"
    assert body["status"] == "queued"
    assert re.fullmatch(r"[0-9a-f]{32}", body["run_id"])
    assert publisher.published == [
        RunRequest(run_id=body["run_id"], resume_file="resumes/me.pdf", job_posting=POSTING)
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"resume_file": "resumes/me.pdf", "job_posting": "too short"},
        {"job_posting": POSTING},
        {**VALID_BODY, "surprise": "x"},
        {**VALID_BODY, "run_id": "chosen-by-caller"},
        {**VALID_BODY, "job_posting": " " * 30},
        {**VALID_BODY, "job_posting": "x" * (MAX_JOB_POSTING_CHARS + 1)},
        {**VALID_BODY, "resume_file": "../../secrets/local.json"},
        {**VALID_BODY, "resume_file": "resumes/../../secrets/local.json"},
        {**VALID_BODY, "resume_file": "/etc/passwd"},
        {**VALID_BODY, "resume_file": "C:\\Users\\me\\cv.pdf"},
        {**VALID_BODY, "resume_file": "resumes/me.pdf\n"},
        {**VALID_BODY, "resume_file": "r" * 256},
    ],
    ids=[
        "short-posting",
        "missing-resume",
        "unknown-field",
        "caller-run-id",
        "blank-posting",
        "oversized-posting",
        "resume-parent-dir",
        "resume-nested-parent-dir",
        "resume-absolute-path",
        "resume-backslash",
        "resume-control-char",
        "resume-too-long",
    ],
)
def test_invalid_run_returns_422_and_publishes_nothing(body: dict[str, str]) -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher, run_states=FakeStore()))

    response = client.post("/runs", json=body)

    assert response.status_code == 422
    assert publisher.published == []


def test_posting_is_trimmed_and_accepted_at_the_size_limit() -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher, run_states=FakeStore()))
    posting = "x" * MAX_JOB_POSTING_CHARS

    response = client.post("/runs", json={**VALID_BODY, "job_posting": f"  {posting}\n"})

    assert response.status_code == 202
    assert [run.job_posting for run in publisher.published] == [posting]


def test_oversized_body_is_rejected_before_parsing() -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher, run_states=FakeStore()))

    response = client.post(
        "/runs",
        content=b"x" * (MAX_BODY_BYTES + 1),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413
    assert publisher.published == []


def test_publish_failure_returns_503_and_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    client = TestClient(create_app(publisher=BrokenPublisher(), run_states=FakeStore()))

    with caplog.at_level(logging.ERROR, logger="careercrew_api.main"):
        response = client.post("/runs", json=VALID_BODY)

    assert response.status_code == 503
    assert "run_id" not in response.json()
    assert "sidecar unreachable" in caplog.text
    assert POSTING not in caplog.text


def test_default_app_wires_the_dapr_publisher_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DAPR_HTTP_PORT", "3600")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.setenv("DAPR_PUBSUB", "queue")
    monkeypatch.setenv("JOBS_TOPIC", "topic")
    monkeypatch.setenv("DAPR_STATESTORE", "state")
    app = create_app()

    with TestClient(app):
        publisher = app.state.publisher

        run_states = app.state.run_states

    assert isinstance(publisher, DaprJobPublisher)
    assert publisher.url == "http://127.0.0.1:3600/v1.0/publish/queue/topic"
    assert isinstance(run_states, DaprRunStateStore)
    assert run_states.url == "http://127.0.0.1:3600/v1.0/state/state"


def test_body_without_a_declared_length_is_rejected() -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher, run_states=FakeStore()))

    def chunks() -> Iterator[bytes]:
        yield b"{}"

    response = client.post("/runs", content=chunks(), headers={"content-type": "application/json"})

    assert response.status_code == 411
    assert publisher.published == []


def test_accepted_run_is_saved_as_queued_before_it_is_published() -> None:
    recorder = OrderRecorder()
    client = TestClient(create_app(publisher=recorder, run_states=recorder))

    response = client.post("/runs", json=VALID_BODY)

    assert response.status_code == 202
    assert recorder.calls == ["save:queued", "publish"]


def test_queued_state_carries_the_returned_run_id() -> None:
    store = FakeStore()
    client = TestClient(create_app(publisher=FakePublisher(), run_states=store))

    run_id = client.post("/runs", json=VALID_BODY).json()["run_id"]

    assert store.saved == [RunState(run_id=run_id, status=RunStatus.QUEUED)]


def test_state_store_failure_returns_503_and_publishes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher, run_states=BrokenStore()))

    with caplog.at_level(logging.ERROR, logger="careercrew_api.main"):
        response = client.post("/runs", json=VALID_BODY)

    assert response.status_code == 503
    assert publisher.published == []
    assert "state store unreachable" in caplog.text
    assert POSTING not in caplog.text


def test_run_that_could_not_be_queued_is_marked_failed() -> None:
    store = FakeStore()
    client = TestClient(create_app(publisher=BrokenPublisher(), run_states=store))

    response = client.post("/runs", json=VALID_BODY)

    assert response.status_code == 503
    assert [state.status for state in store.saved] == [RunStatus.QUEUED, RunStatus.FAILED]
    assert store.saved[-1].error == "The run could not be queued."


def test_get_run_returns_the_saved_state() -> None:
    state = RunState(run_id=RUN_ID, status=RunStatus.SUCCEEDED, result="A summary.")
    client = TestClient(create_app(publisher=FakePublisher(), run_states=FakeStore(state)))

    response = client.get(f"/runs/{RUN_ID}")

    assert response.status_code == 200
    assert response.json() == {
        "schema_version": "1",
        "run_id": RUN_ID,
        "status": "succeeded",
        "result": "A summary.",
        "error": None,
    }


def test_get_run_follows_a_post() -> None:
    client = TestClient(create_app(publisher=FakePublisher(), run_states=FakeStore()))
    run_id = client.post("/runs", json=VALID_BODY).json()["run_id"]

    response = client.get(f"/runs/{run_id}")

    assert response.status_code == 200
    assert response.json()["status"] == "queued"


def test_get_unknown_run_returns_404() -> None:
    client = TestClient(create_app(publisher=FakePublisher(), run_states=FakeStore()))

    assert client.get(f"/runs/{RUN_ID}").status_code == 404


@pytest.mark.parametrize(
    "run_id",
    ["abc", RUN_ID.upper(), RUN_ID + "0", "g" * 32, "..secrets", f"{RUN_ID}%0A"],
    ids=["short", "upper-case", "too-long", "not-hex", "dots", "trailing-newline"],
)
def test_get_run_rejects_ids_the_server_could_not_have_minted(run_id: str) -> None:
    client = TestClient(create_app(publisher=FakePublisher(), run_states=BrokenStore()))

    assert client.get(f"/runs/{run_id}").status_code == 422


def test_get_run_with_an_encoded_slash_never_reaches_the_store() -> None:
    # The decoded slash makes it a different path, so no route matches; BrokenStore would be 503.
    client = TestClient(create_app(publisher=FakePublisher(), run_states=BrokenStore()))

    assert client.get("/runs/..%2F..%2Fsecrets").status_code == 404


def test_get_run_returns_503_when_the_state_store_is_down(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = TestClient(create_app(publisher=FakePublisher(), run_states=BrokenStore()))

    with caplog.at_level(logging.ERROR, logger="careercrew_api.main"):
        response = client.get(f"/runs/{RUN_ID}")

    assert response.status_code == 503
    assert "state store unreachable" in caplog.text


def test_passing_only_one_dependency_is_a_mistake() -> None:
    with pytest.raises(ValueError, match="both"):
        create_app(publisher=FakePublisher())


def test_publish_failure_with_the_store_down_too_still_returns_503() -> None:
    class DownAfterQueued(BrokenStore):
        async def save(self, state: RunState) -> None:
            if state.status is not RunStatus.QUEUED:
                raise RunStateError("state store unreachable")

    client = TestClient(create_app(publisher=BrokenPublisher(), run_states=DownAfterQueued()))

    assert client.post("/runs", json=VALID_BODY).status_code == 503
