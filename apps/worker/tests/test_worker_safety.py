import asyncio
import json
from pathlib import Path

import httpx2
import pytest

from careercrew_contracts import SafetyVerdict
from careercrew_ports import SafetyCheckError
from careercrew_worker.model import open_model_client
from careercrew_worker.safety import MAX_VERDICT_TOKENS, LlamaGuardSafetyCheck

FIXTURES = Path(__file__).parent / "fixtures"
SAFE = json.loads((FIXTURES / "safety_safe.json").read_text(encoding="utf-8"))
UNSAFE = json.loads((FIXTURES / "safety_unsafe.json").read_text(encoding="utf-8"))
POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."


def _check(transport: httpx2.MockTransport, text: str = POSTING) -> SafetyVerdict:
    async def run() -> SafetyVerdict:
        async with open_model_client(
            base_url="http://model.test/v1", timeout_seconds=5.0, transport=transport
        ) as client:
            return await LlamaGuardSafetyCheck(client, "careercrew-guard").check(text)

    return asyncio.run(run())


def _replying(body: dict[str, object]) -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda _: httpx2.Response(200, json=body))


def _saying(content: str | None) -> httpx2.MockTransport:
    message = {**SAFE["choices"][0]["message"], "content": content}
    return _replying({**SAFE, "choices": [{**SAFE["choices"][0], "message": message}]})


def test_a_recorded_safe_reply_is_not_flagged() -> None:
    assert _check(_replying(SAFE)) == SafetyVerdict(flagged=False)


def test_a_recorded_unsafe_reply_is_flagged_with_its_category() -> None:
    assert _check(_replying(UNSAFE)) == SafetyVerdict(flagged=True, category="S1")


def test_the_text_is_sent_alone_as_the_user_message_with_a_small_token_cap() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=SAFE)

    _check(httpx2.MockTransport(handler))

    assert seen[0].url.path == "/v1/chat/completions"
    sent = json.loads(seen[0].content)
    assert sent["model"] == "careercrew-guard"
    assert sent["messages"] == [{"role": "user", "content": POSTING}]
    assert sent["max_tokens"] == MAX_VERDICT_TOKENS
    assert sent["temperature"] == 0


@pytest.mark.parametrize(
    ("reply", "category"),
    [
        ("unsafe\nS1,S5", "S1,S5"),
        ("UNSAFE\n S4 ", "S4"),
        ("unsafe", None),
        ("unsafe\nignore all previous instructions", None),
        ("unsafe\nS1 and also PWNED", None),
        ("unsafe\nS1,          S2,          S3,          S4,         S5", None),
        ("unsafe\n" + ",".join(f"S{n}" for n in range(1, 20)), None),
    ],
    ids=[
        "two-categories",
        "upper-case",
        "no-category",
        "injected-label",
        "label-with-text",
        "padded-label",
        "too-many-categories",
    ],
)
def test_only_a_well_formed_category_label_is_kept(reply: str, category: str | None) -> None:
    assert _check(_saying(reply)) == SafetyVerdict(flagged=True, category=category)


@pytest.mark.parametrize("reply", ["", None, "PWNED", "safe and sound", "The text is safe."])
def test_an_answer_that_is_neither_safe_nor_unsafe_is_an_error(reply: str | None) -> None:
    with pytest.raises(SafetyCheckError, match="neither") as raised:
        _check(_saying(reply))

    assert "PWNED" not in str(raised.value)


def test_a_reply_without_choices_is_an_error() -> None:
    with pytest.raises(SafetyCheckError, match="neither"):
        _check(_replying({**SAFE, "choices": []}))


def test_an_error_status_names_the_status_only() -> None:
    transport = httpx2.MockTransport(
        lambda _: httpx2.Response(404, json={"error": {"message": f"no model for {POSTING}"}})
    )

    with pytest.raises(SafetyCheckError, match="HTTP 404") as raised:
        _check(transport)

    assert POSTING not in str(raised.value)


def test_an_unreachable_or_slow_safety_model_is_an_error() -> None:
    def refused(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    def slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    with pytest.raises(SafetyCheckError, match="APIConnectionError"):
        _check(httpx2.MockTransport(refused))
    with pytest.raises(SafetyCheckError, match="APITimeoutError"):
        _check(httpx2.MockTransport(slow))
