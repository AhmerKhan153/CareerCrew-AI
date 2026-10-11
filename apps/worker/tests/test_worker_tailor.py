"""The Tailor agent through Agent Framework's real OpenAI client, against a recorded reply."""

import asyncio
import json
from pathlib import Path

import httpx2

from careercrew_agents import ModelInfo, TailorAgent, TailorPrompt
from careercrew_agents.tailor import LineToTailor
from careercrew_contracts import LineChange, ResumeLine
from careercrew_models import open_model_client
from careercrew_worker.model import agent_chat_client

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "tailor_completion.json").read_text(encoding="utf-8"))
RUN_ID = "0af7651916cd43dd8448eb211c80319c"
PROMPT = TailorPrompt(system="Reword the line.", reminder="Add no facts.")
LINE = LineToTailor(
    ResumeLine(
        n=4,
        section="Experience",
        text="Mentored four junior engineers through code reviews and pairing",
    ),
    ("Coaching and mentoring engineers",),
)


def _reword(transport: httpx2.MockTransport) -> LineChange | None:
    async def run() -> LineChange | None:
        async with open_model_client(
            base_url="http://model.test/v1", timeout_seconds=5.0, transport=transport
        ) as client:
            agent = TailorAgent(
                agent_chat_client(client, "qwen3:4b"),
                PROMPT,
                ModelInfo(name="qwen3:4b", provider="ollama"),
                reasoning_effort="none",
            )
            return await agent.reword(RUN_ID, LINE)

    return asyncio.run(run())


def test_a_recorded_ollama_reply_becomes_a_change_to_the_line_that_was_sent() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=RECORDED)

    change = _reword(httpx2.MockTransport(handler))

    assert change == LineChange(
        n=4,
        text="Coached four junior engineers through code reviews and pairing",
        reason="coaching and mentoring engineers",
    )
    sent = json.loads(seen[0].content)
    assert sent["model"] == "qwen3:4b"
    assert sent["messages"][0] == {"role": "system", "content": "Reword the line."}
    assert sent["messages"][1]["content"].startswith("<resume_line>\nMentored four junior")
    schema = sent["response_format"]["json_schema"]["schema"]
    assert list(schema["properties"]) == ["reason", "text"]
    assert (sent["temperature"], sent["reasoning_effort"]) == (0, "none")
    assert "tools" not in sent
