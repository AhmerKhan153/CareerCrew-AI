import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from openai import AsyncOpenAI

from careercrew_ports import ChatModelError
from careercrew_worker.model import MAX_OUTPUT_TOKENS, OpenAIChatModel

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "chat_completion.json").read_text(encoding="utf-8"))
SYSTEM = "Summarise the posting."
USER = "<job_posting>\nWe are hiring a Cloud AI Engineer.\n</job_posting>"


def _complete(transport: httpx2.MockTransport) -> str:
    async def run() -> str:
        async with (
            httpx2.AsyncClient(transport=transport) as http_client,
            AsyncOpenAI(
                base_url="http://model.test/v1",
                api_key="test",
                http_client=http_client,
                max_retries=0,
            ) as client,
        ):
            return await OpenAIChatModel(client, model="qwen3:4b").complete(
                system=SYSTEM, user=USER
            )

    return asyncio.run(run())


def _replying(body: dict[str, object]) -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda _: httpx2.Response(200, json=body))


def test_returns_the_text_of_a_recorded_ollama_reply() -> None:
    assert _complete(_replying(RECORDED)) == (
        "Cloud AI Engineer position requiring Azure and Python experience."
    )


def test_sends_the_model_name_both_messages_and_a_token_cap() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=RECORDED)

    _complete(httpx2.MockTransport(handler))

    assert len(seen) == 1
    assert seen[0].url.path == "/v1/chat/completions"
    sent = json.loads(seen[0].content)
    assert sent["model"] == "qwen3:4b"
    assert sent["max_tokens"] == MAX_OUTPUT_TOKENS
    assert sent["messages"] == [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": USER},
    ]
    assert "tools" not in sent


def test_error_status_raises_chat_model_error_with_the_status_only() -> None:
    transport = httpx2.MockTransport(
        lambda _: httpx2.Response(404, json={"error": {"message": "model 'qwen3:4b' not found"}})
    )

    with pytest.raises(ChatModelError, match="HTTP 404") as raised:
        _complete(transport)

    assert USER not in str(raised.value)


def test_unreachable_model_raises_chat_model_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    with pytest.raises(ChatModelError, match="APIConnectionError"):
        _complete(httpx2.MockTransport(handler))


def test_timeout_raises_chat_model_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    with pytest.raises(ChatModelError, match="APITimeoutError"):
        _complete(httpx2.MockTransport(handler))


@pytest.mark.parametrize("content", ["", "   \n", None])
def test_a_reply_without_text_raises_chat_model_error(content: str | None) -> None:
    message = {**RECORDED["choices"][0]["message"], "content": content}
    body = {**RECORDED, "choices": [{**RECORDED["choices"][0], "message": message}]}

    with pytest.raises(ChatModelError, match="no text"):
        _complete(_replying(body))


def test_a_reply_without_choices_raises_chat_model_error() -> None:
    with pytest.raises(ChatModelError, match="no text"):
        _complete(_replying({**RECORDED, "choices": []}))
