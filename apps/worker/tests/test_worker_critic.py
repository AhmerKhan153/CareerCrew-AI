"""The Critic agent through Agent Framework's real OpenAI client, against a recorded reply."""

import asyncio
import json
from pathlib import Path

import httpx2

from careercrew_agents import CriticAgent, CriticPrompt, ModelInfo
from careercrew_contracts import LineChange, LineVerdict
from careercrew_models import open_model_client
from careercrew_worker.model import agent_chat_client

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "critic_completion.json").read_text(encoding="utf-8"))
RUN_ID = "0af7651916cd43dd8448eb211c80319c"
PROMPT = CriticPrompt(system="Look for new facts.", reminder="Judge only these two lines.")
ORIGINAL = "Mentored four junior engineers through code reviews and pairing"
CHANGE = LineChange(
    n=4,
    text="Led a team of 20 engineers and mentored four junior engineers through code reviews",
    reason="eval",
)


def test_a_recorded_reply_of_another_model_family_refuses_a_planted_claim() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=RECORDED)

    async def judge() -> LineVerdict:
        async with open_model_client(
            base_url="http://model.test/v1",
            timeout_seconds=5.0,
            transport=httpx2.MockTransport(handler),
        ) as client:
            agent = CriticAgent(
                agent_chat_client(client, "phi4-mini"),
                PROMPT,
                ModelInfo(name="phi4-mini", provider="ollama"),
            )
            return await agent.judge(RUN_ID, ORIGINAL, CHANGE)

    verdict = asyncio.run(judge())

    assert (verdict.n, verdict.supported) == (4, False)
    assert verdict.reason
    sent = json.loads(seen[0].content)
    assert sent["model"] == "phi4-mini"
    assert sent["messages"][0] == {"role": "system", "content": "Look for new facts."}
    assert sent["messages"][1]["content"].startswith(f"<original_line>\n{ORIGINAL}\n")
    schema = sent["response_format"]["json_schema"]["schema"]
    assert list(schema["properties"]) == ["reason", "supported"]
    assert (sent["temperature"], sent["seed"]) == (0, 0)
    assert "reasoning_effort" not in sent
    assert "tools" not in sent
