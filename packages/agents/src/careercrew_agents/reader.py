"""The Reader agent: turns an untrusted job posting into `JobRequirements`, and nothing else.

It is an agent with no tools (`StructuredAgent`). Whatever a posting talks the model into, the
only thing that can come back is a list that fits `ReaderOutput`; the run ID is added here and
never asked of the model.
"""

import logging
from dataclasses import dataclass
from typing import Any, Protocol

from agent_framework import SupportsChatGetResponse
from pydantic import BaseModel, ConfigDict, Field

from careercrew_agents.structured import ModelInfo, StructuredAgent, delimited
from careercrew_contracts import Importance, JobRequirement, JobRequirements, RunRequest
from careercrew_telemetry import Tracer

logger = logging.getLogger(__name__)

MAX_POSTING_CHARS = 20_000
MAX_OUTPUT_TOKENS = 2048

_POSTING_TAG = "job_posting"


class Reader(Protocol):
    async def extract(self, request: RunRequest) -> JobRequirements:
        """Return what the posting asks for, or raise `ChatModelError`."""
        ...


@dataclass(frozen=True)
class ReaderPrompt:
    """The two prompt texts around the posting: the task before it, a reminder after it."""

    system: str
    reminder: str


class _Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement: str = Field(min_length=2, max_length=200)
    importance: Importance


class ReaderOutput(BaseModel):
    """The shape the model must answer in. Limits keep a talked-into model from flooding us."""

    model_config = ConfigDict(extra="forbid")

    role_title: str = Field(min_length=1, max_length=120)
    requirements: list[_Requirement] = Field(min_length=1, max_length=40)


class ReaderAgent:
    """Asks the model for a `ReaderOutput` and turns it into `JobRequirements`."""

    def __init__(
        self,
        client: SupportsChatGetResponse[Any],
        prompt: ReaderPrompt,
        model: ModelInfo,
        *,
        reasoning_effort: str | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._agent = StructuredAgent(
            client,
            name="reader",
            instructions=prompt.system,
            shape=ReaderOutput,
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

    async def extract(self, request: RunRequest) -> JobRequirements:
        if len(request.job_posting) > MAX_POSTING_CHARS:
            logger.info(
                "Run %s: posting cut to %d characters for the model",
                request.run_id,
                MAX_POSTING_CHARS,
            )
        user = as_user_message(request.job_posting, self._reminder)
        output = await self._agent.ask(user, run_id=request.run_id)
        return _as_requirements(request.run_id, output)


def as_user_message(job_posting: str, reminder: str) -> str:
    """Wrap the untrusted posting in tags it cannot close itself, so it stays data.

    The reminder comes last: a small model tends to obey whatever it read most recently.
    """
    posting = delimited(_POSTING_TAG, job_posting[:MAX_POSTING_CHARS])
    return f"{posting}\n\n{reminder}"


def _as_requirements(run_id: str, output: ReaderOutput) -> JobRequirements:
    return JobRequirements(
        run_id=run_id,
        role_title=output.role_title,
        requirements=[
            JobRequirement(requirement=item.requirement, importance=item.importance)
            for item in output.requirements
        ],
    )
