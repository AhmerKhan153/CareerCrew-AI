import pytest
from fastapi.testclient import TestClient

from careercrew_api.main import create_app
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
    assert len(body["run_id"]) == 32
    assert publisher.published == [
        RunRequest(run_id=body["run_id"], resume_file="resumes/me.pdf", job_posting=POSTING)
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"resume_file": "resumes/me.pdf", "job_posting": "too short"},
        {"job_posting": POSTING},
        {**VALID_BODY, "surprise": "x"},
    ],
    ids=["short-posting", "missing-resume", "unknown-field"],
)
def test_invalid_run_returns_422_and_publishes_nothing(body: dict[str, str]) -> None:
    publisher = FakePublisher()
    client = TestClient(create_app(publisher=publisher))

    response = client.post("/runs", json=body)

    assert response.status_code == 422
    assert publisher.published == []


def test_publish_failure_returns_503() -> None:
    client = TestClient(create_app(publisher=BrokenPublisher()))

    response = client.post("/runs", json=VALID_BODY)

    assert response.status_code == 503
    assert "run_id" not in response.json()
