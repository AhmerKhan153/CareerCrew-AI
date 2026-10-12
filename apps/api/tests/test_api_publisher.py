import asyncio
import json

import httpx
import pytest

from careercrew_api.publisher import DaprJobPublisher
from careercrew_contracts import ApprovalDecision, RunRequest
from careercrew_ports import JobPublishError

POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."


def _publish(handler: httpx.MockTransport, request: RunRequest) -> None:
    async def run() -> None:
        async with httpx.AsyncClient(transport=handler, base_url="http://dapr.test") as client:
            await DaprJobPublisher(
                client, pubsub="jobs", topic="runs", decisions_topic="decisions"
            ).publish(request)

    asyncio.run(run())


def test_publishes_run_request_to_dapr_topic() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    run = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)
    _publish(httpx.MockTransport(handler), run)

    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert seen[0].url.path == "/v1.0/publish/jobs/runs"
    assert json.loads(seen[0].content) == run.model_dump(mode="json")


def test_dapr_error_status_raises_job_publish_error() -> None:
    run = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)
    transport = httpx.MockTransport(lambda _: httpx.Response(500))

    with pytest.raises(JobPublishError):
        _publish(transport, run)


def test_unknown_component_error_names_the_status_and_dapr_code() -> None:
    run = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)
    error = {"errorCode": "ERR_PUBSUB_NOT_FOUND", "message": "pubsub jobs is not found"}
    transport = httpx.MockTransport(lambda _: httpx.Response(404, json=error))

    with pytest.raises(JobPublishError, match=r"404.*ERR_PUBSUB_NOT_FOUND") as raised:
        _publish(transport, run)

    assert POSTING not in str(raised.value)


def test_unreachable_sidecar_raises_job_publish_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    run = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)

    with pytest.raises(JobPublishError):
        _publish(httpx.MockTransport(handler), run)


def test_a_decision_goes_to_its_own_topic_on_the_same_component() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    decision = ApprovalDecision(run_id="0123456789abcdef0123456789abcdef", rejected_lines=[4])

    async def publish() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, base_url="http://dapr.test") as client:
            publisher = DaprJobPublisher(client, "jobs", "runs", "decisions")
            await publisher.publish_decision(decision)

    asyncio.run(publish())

    assert seen[0].url.path == "/v1.0/publish/jobs/decisions"
    assert json.loads(seen[0].content) == decision.model_dump(mode="json")


def test_a_decision_dapr_refuses_is_a_job_publish_error() -> None:
    decision = ApprovalDecision(run_id="0123456789abcdef0123456789abcdef")

    async def publish() -> None:
        transport = httpx.MockTransport(lambda _: httpx.Response(500, json={"errorCode": "ERR_X"}))
        async with httpx.AsyncClient(transport=transport, base_url="http://dapr.test") as client:
            await DaprJobPublisher(client, "jobs", "runs", "decisions").publish_decision(decision)

    with pytest.raises(JobPublishError, match=r"the decision on run .*HTTP 500 ERR_X"):
        asyncio.run(publish())
