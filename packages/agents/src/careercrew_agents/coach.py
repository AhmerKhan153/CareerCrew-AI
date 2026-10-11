"""The Interview Coach's agent: one interview question for each gap of a run.

`CoachAgent` is the model: an agent with no tools that is given a job title and one requirement
and may only answer with a question and what to listen for. `InterviewCoach` is the code
around it and implements the `Coach` port: it picks the gaps (the required ones first, at most
`MAX_GAPS`) and asks about each in turn. It runs inside the Coach's own service; the Worker
reaches it over A2A.
"""

import logging
from typing import Any

from agent_framework import SupportsChatGetResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from careercrew_agents.structured import (
    AgentPrompt,
    ModelInfo,
    StructuredAgent,
    delimited,
    strip_tags,
)
from careercrew_contracts import (
    CoachRequest,
    Importance,
    InterviewQuestion,
    InterviewQuestions,
    JobRequirement,
)
from careercrew_telemetry import Tracer

logger = logging.getLogger(__name__)

# One model call for each gap; the required ones come first.
MAX_GAPS = 8
MAX_OUTPUT_TOKENS = 256
MAX_TEXT_CHARS = 500

_TITLE_TAG = "job_title"
_REQUIREMENT_TAG = "requirement"

CoachPrompt = AgentPrompt


class CoachOutput(BaseModel):
    """The shape the model must answer in: one question."""

    model_config = ConfigDict(extra="forbid")

    # Longer than a question keeps: a model does not count characters. `ask` cuts both.
    question: str = Field(min_length=1, max_length=1500)
    listen_for: str = Field(default="", max_length=1500)


class CoachAgent:
    """Asks the model for one interview question about one requirement. It has no tools."""

    def __init__(
        self,
        client: SupportsChatGetResponse[Any],
        prompt: CoachPrompt,
        model: ModelInfo,
        *,
        reasoning_effort: str | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._agent = StructuredAgent(
            client,
            name="coach",
            instructions=prompt.system,
            shape=CoachOutput,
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

    async def ask(
        self, run_id: str, role_title: str, gap: JobRequirement
    ) -> InterviewQuestion | None:
        """The model's question about the gap, or None when nothing usable came back."""
        user = as_user_message(role_title, gap.requirement, self._reminder)
        output = await self._agent.ask(user, run_id=run_id)
        try:
            return InterviewQuestion(
                gap=gap.requirement,
                question=_one_line(output.question)[:MAX_TEXT_CHARS],
                listen_for=_one_line(output.listen_for)[:MAX_TEXT_CHARS],
            )
        except ValidationError:
            return None  # nothing is left of the question once it is put on one line


class InterviewCoach:
    """Asks the agent about each gap in turn. Implements the `Coach` port."""

    def __init__(self, agent: CoachAgent) -> None:
        self._agent = agent

    @property
    def model(self) -> ModelInfo:
        return self._agent.model

    async def questions(self, request: CoachRequest) -> InterviewQuestions:
        must_first = sorted(request.gaps, key=lambda gap: gap.importance is not Importance.MUST)
        questions = []
        for gap in must_first[:MAX_GAPS]:
            question = await self._agent.ask(request.run_id, request.role_title, gap)
            if question is not None:
                questions.append(question)
        logger.info(
            "Run %s: the Coach wrote %d questions for %d gaps",
            request.run_id,
            len(questions),
            len(request.gaps),
        )
        return InterviewQuestions(run_id=request.run_id, questions=questions)


def as_user_message(role_title: str, requirement: str, reminder: str) -> str:
    """The job title and the requirement, each in a block that neither can close or imitate."""
    return "\n\n".join(
        [
            delimited(_TITLE_TAG, _field(role_title)),
            delimited(_REQUIREMENT_TAG, _field(requirement)),
            reminder,
        ]
    )


def _field(text: str) -> str:
    """Untrusted text on one line, cut, with both of the message's tags removed from it."""
    return _one_line(strip_tags((_TITLE_TAG, _REQUIREMENT_TAG), text))[:MAX_TEXT_CHARS]


def _one_line(text: str) -> str:
    return " ".join(text.split())
