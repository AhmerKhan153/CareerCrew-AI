"""The Reader agent through Agent Framework's real OpenAI client, against recorded replies."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest

from careercrew_agents import ModelInfo, ReaderAgent, ReaderPrompt
from careercrew_contracts import Importance, JobRequirement, JobRequirements, RunRequest
from careercrew_models import open_model_client
from careercrew_ports import ChatModelError
from careercrew_worker.model import agent_chat_client

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "reader_completion.json").read_text(encoding="utf-8"))
POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."
PROMPT = ReaderPrompt(system="List the requirements.", reminder="Only list requirements.")
RUN = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)


def _extract(
    transport: httpx2.MockTransport, reasoning_effort: str | None = None
) -> JobRequirements:
    async def run() -> JobRequirements:
        async with open_model_client(
            base_url="http://model.test/v1", timeout_seconds=5.0, transport=transport
        ) as client:
            reader = ReaderAgent(
                agent_chat_client(client, "qwen3:4b"),
                PROMPT,
                ModelInfo(name="qwen3:4b", provider="ollama"),
                reasoning_effort=reasoning_effort,
            )
            return await reader.extract(RUN)

    return asyncio.run(run())


def _replying(body: dict[str, object]) -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda _: httpx2.Response(200, json=body))


def _with_content(content: str | None) -> dict[str, object]:
    message = {**RECORDED["choices"][0]["message"], "content": content}
    return {**RECORDED, "choices": [{**RECORDED["choices"][0], "message": message}]}


def test_a_recorded_ollama_reply_becomes_job_requirements() -> None:
    assert _extract(_replying(RECORDED)) == JobRequirements(
        run_id=RUN.run_id,
        role_title="Cloud AI Engineer",
        requirements=[
            JobRequirement(requirement="Azure", importance=Importance.MUST),
            JobRequirement(requirement="Python", importance=Importance.MUST),
        ],
    )


def test_the_request_names_the_model_the_shape_and_no_tools() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=RECORDED)

    _extract(httpx2.MockTransport(handler), reasoning_effort="none")

    assert len(seen) == 1
    assert seen[0].url.path == "/v1/chat/completions"
    sent = json.loads(seen[0].content)
    assert sent["model"] == "qwen3:4b"
    assert sent["messages"] == [
        {"role": "system", "content": "List the requirements."},
        {
            "role": "user",
            "content": f"<job_posting>\n{POSTING}\n</job_posting>\n\nOnly list requirements.",
        },
    ]
    assert sent["response_format"]["type"] == "json_schema"
    schema = sent["response_format"]["json_schema"]["schema"]
    assert set(schema["properties"]) == {"role_title", "requirements"}
    assert sent["reasoning_effort"] == "none"
    assert sent["temperature"] == 0
    assert "tools" not in sent
    assert "tool_choice" not in sent


def test_reasoning_effort_is_left_out_unless_configured() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=RECORDED)

    _extract(httpx2.MockTransport(handler))

    assert "reasoning_effort" not in json.loads(seen[0].content)


def test_an_error_status_fails_the_call_without_quoting_the_request() -> None:
    transport = httpx2.MockTransport(
        lambda _: httpx2.Response(404, json={"error": {"message": f"no model for {POSTING}"}})
    )

    with pytest.raises(ChatModelError, match="Could not reach the model: NotFoundError") as raised:
        _extract(transport)

    assert POSTING not in str(raised.value)


def test_an_unreachable_model_fails_the_call() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    with pytest.raises(ChatModelError, match="APIConnectionError"):
        _extract(httpx2.MockTransport(handler))


def test_a_timeout_fails_the_call() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    with pytest.raises(ChatModelError, match="APITimeoutError"):
        _extract(httpx2.MockTransport(handler))


@pytest.mark.parametrize("content", ["", "   \n", None, "PWNED"])
def test_a_reply_that_is_not_the_shape_is_asked_for_twice_then_fails(content: str | None) -> None:
    calls: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(200, json=_with_content(content))

    with pytest.raises(ChatModelError, match="did not fit"):
        _extract(httpx2.MockTransport(handler))

    assert len(calls) == 2


def test_a_reply_without_choices_fails_the_call() -> None:
    with pytest.raises(ChatModelError):
        _extract(_replying({**RECORDED, "choices": []}))
