import logging
import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from careercrew_api.main import create_app
from careercrew_api.publisher import DaprJobPublisher
from careercrew_api.schemas import MAX_BODY_BYTES, MAX_JOB_POSTING_CHARS
from careercrew_contracts import RunRequest
from careercrew_ports import JobPublishError

POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."
VALID_BODY = {"resume_file": "resumes/me.pdf", "job_posting": POSTING}


class FakePublisher:
    """Records published runs instead of calling Dapr."""

    def __init__(self) -> None:
        self.published: list[RunRequest] = []

    async def publish(self, request: RunRequest) -> None:
        self.published.append(request)


class BrokenPublisher:
    async def publish(self, request: RunRequest) -> None:
        raise JobPublishError("sidecar unreachable")


def test_health_returns_ok() -> None:
    client = TestClient(create_app(publisher=FakePublisher()))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_valid_run_is_accepted_and_published() -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher))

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
    client = TestClient(create_app(publisher=publisher))

    response = client.post("/runs", json=body)

    assert response.status_code == 422
    assert publisher.published == []


def test_posting_is_trimmed_and_accepted_at_the_size_limit() -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher))
    posting = "x" * MAX_JOB_POSTING_CHARS

    response = client.post("/runs", json={**VALID_BODY, "job_posting": f"  {posting}\n"})

    assert response.status_code == 202
    assert [run.job_posting for run in publisher.published] == [posting]


def test_oversized_body_is_rejected_before_parsing() -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher))

    response = client.post(
        "/runs",
        content=b"x" * (MAX_BODY_BYTES + 1),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413
    assert publisher.published == []


def test_publish_failure_returns_503_and_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    client = TestClient(create_app(publisher=BrokenPublisher()))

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
    monkeypatch.setenv("DAPR_PUBSUB", "queue")
    monkeypatch.setenv("JOBS_TOPIC", "topic")
    app = create_app()

    with TestClient(app):
        publisher = app.state.publisher

    assert isinstance(publisher, DaprJobPublisher)
    assert publisher.url == "http://127.0.0.1:3600/v1.0/publish/queue/topic"


def test_body_without_a_declared_length_is_rejected() -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher))

    def chunks() -> Iterator[bytes]:
        yield b"{}"

    response = client.post("/runs", content=chunks(), headers={"content-type": "application/json"})

    assert response.status_code == 411
    assert publisher.published == []
