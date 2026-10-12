"""The Critic: checks every line the Tailor changed against the resume's own line.

Two parts. `CriticAgent` is the model, from a different family than the Tailor's: an agent
with no tools that is given an original line and its rewrite and may only answer yes or no
with a reason. `ResumeCritic` is the code around it. It fetches each original through the
`get_resume_line` tool itself, so the check cannot be skipped and the model cannot look at
another line; a change to a line the resume does not have is refused without asking the model.
Whether a draft is approved is counted here, never asked of the model.
"""

import logging
from typing import Any, Protocol

from agent_framework import SupportsChatGetResponse
from pydantic import BaseModel, ConfigDict, Field

from careercrew_agents.structured import (
    AgentPrompt,
    ModelInfo,
    StructuredAgent,
    delimited,
    strip_tags,
)
from careercrew_contracts import CriticVerdict, LineChange, LineVerdict, TailoredResume
from careercrew_ports import ResumeTools
from careercrew_telemetry import Tracer

logger = logging.getLogger(__name__)

MAX_OUTPUT_TOKENS = 256
MAX_REASON_CHARS = 300
MAX_ORIGINAL_CHARS = 500

_ORIGINAL_TAG = "original_line"
_REWRITE_TAG = "rewritten_line"
_NO_SUCH_LINE = "The resume has no such line"
_NO_REASON = "No reason given"

CriticPrompt = AgentPrompt


class CriticOutput(BaseModel):
    """The shape the model must answer in: one verdict."""

    model_config = ConfigDict(extra="forbid")

    # The order is the order the model writes in: it has to say what it found before it
    # commits to yes or no.
    # Longer than a verdict keeps: a model does not count characters, and one long reason
    # should not cost the whole review. `judge` cuts it.
    reason: str = Field(min_length=1, max_length=1000)
    supported: bool


class Critic(Protocol):
    async def review(self, draft: TailoredResume) -> CriticVerdict:
        """Judge every change of the draft against the stored resume.

        Raises `ChatModelError` when the model fails and `ResumeToolsError` when the resume
        cannot be read.
        """
        ...


class CriticAgent:
    """Asks the model whether an original line supports its rewrite. It has no tools."""

    def __init__(
        self,
        client: SupportsChatGetResponse[Any],
        prompt: CriticPrompt,
        model: ModelInfo,
        *,
        reasoning_effort: str | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._agent = StructuredAgent(
            client,
            name="critic",
            instructions=prompt.system,
            shape=CriticOutput,
            model=model,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            reasoning_effort=reasoning_effort,
            tracer=tracer,
        )
        self._reminder = prompt.reminder

    @property
    def model(self) -> ModelInfo:
        return self._agent.model

    @property
    def tools(self) -> list[Any]:
        """The tools the model may call. Always empty; here so a test can say so."""
        return self._agent.tools

    async def judge(self, run_id: str, original: str, change: LineChange) -> LineVerdict:
        """The model's verdict on one change, given the line it replaces."""
        user = as_user_message(original, change.text, self._reminder)
        output = await self._agent.ask(user, run_id=run_id)
        reason = " ".join(output.reason.split())[:MAX_REASON_CHARS] or _NO_REASON
        return LineVerdict(n=change.n, supported=output.supported, reason=reason)


class ResumeCritic:
    """Fetches each changed line's original and asks the agent about the pair."""

    def __init__(self, tools: ResumeTools, agent: CriticAgent) -> None:
        self._tools = tools
        self._agent = agent

    @property
    def model(self) -> ModelInfo:
        return self._agent.model

    async def review(self, draft: TailoredResume) -> CriticVerdict:
        verdicts = [await self._judge(draft, change) for change in draft.change_log.changes]
        refused = sum(not verdict.supported for verdict in verdicts)
        logger.info(
            "Run %s: the Critic refused %d of %d changes in round %d",
            draft.run_id,
            refused,
            len(verdicts),
            draft.round,
        )
        return CriticVerdict(
            run_id=draft.run_id,
            resume_id=draft.resume_id,
            round=draft.round,
            approved=refused == 0,
            verdicts=verdicts,
        )

    async def _judge(self, draft: TailoredResume, change: LineChange) -> LineVerdict:
        line = await self._tools.get_resume_line(draft.resume_id, change.n)
        if line is None or line.n != change.n:
            # Nothing to compare with: refused here, without a model call.
            return LineVerdict(n=change.n, supported=False, reason=_NO_SUCH_LINE)
        verdict = await self._agent.judge(draft.run_id, line.text, change)
        # Kept with the verdict: a person is shown both wordings, and the file is written from it.
        return verdict.model_copy(update={"original": line.text[:MAX_ORIGINAL_CHARS]})


def as_user_message(original: str, rewrite: str, reminder: str) -> str:
    """The two lines, each in a block that neither of them can close or imitate."""
    return "\n\n".join(
        [
            delimited(_ORIGINAL_TAG, _line(original)),
            delimited(_REWRITE_TAG, _line(rewrite)),
            reminder,
        ]
    )


def _line(text: str) -> str:
    """Untrusted text on one line, with both of the message's tags removed from it."""
    return " ".join(strip_tags((_ORIGINAL_TAG, _REWRITE_TAG), text).split())
