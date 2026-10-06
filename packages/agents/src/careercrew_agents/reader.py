"""The Reader agent: turns an untrusted job posting into `JobRequirements`, and nothing else.

It is an Agent Framework agent with no tools. Whatever a posting talks the model into, the
only thing that can come back is a list that fits `ReaderOutput`; the run ID is added here and
never asked of the model.
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from agent_framework import Agent, SupportsChatGetResponse
from agent_framework.exceptions import AgentFrameworkException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from careercrew_contracts import Importance, JobRequirement, JobRequirements, RunRequest
from careercrew_ports import ChatModelError
from careercrew_telemetry import Telemetry, Tracer, chat_span, record_token_usage

logger = logging.getLogger(__name__)

MAX_POSTING_CHARS = 20_000
MAX_OUTPUT_TOKENS = 2048
# A small model sometimes answers outside the shape; one more try usually fixes it.
MAX_ATTEMPTS = 2

_POSTING_TAG = re.compile(r"<[\s/]*job_posting\s*>", re.IGNORECASE)


class Reader(Protocol):
    async def extract(self, request: RunRequest) -> JobRequirements:
        """Return what the posting asks for, or raise `ChatModelError`."""
        ...


@dataclass(frozen=True)
class ReaderPrompt:
    """The two prompt texts around the posting: the task before it, a reminder after it."""

    system: str
    reminder: str


@dataclass(frozen=True)
class ModelInfo:
    """What a trace says about the model behind the agent. Names only."""

    name: str
    provider: str
    server_address: str | None = None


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
        # No `tools`: an agent that reads untrusted text must have nothing to call.
        self._agent = Agent(client=client, name="reader", instructions=prompt.system)
        self._reminder = prompt.reminder
        self._model = model
        self._tracer = tracer or Telemetry.disabled().tracer(__name__)
        self._options: dict[str, Any] = {
            "response_format": ReaderOutput,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "temperature": 0,
        }
        if reasoning_effort:
            self._options["reasoning_effort"] = reasoning_effort

    @property
    def model(self) -> ModelInfo:
        return self._model

    @property
    def tools(self) -> list[Any]:
        """The tools the model may call. Always empty; here so a test can say so."""
        return list(self._agent.default_options.get("tools") or [])

    async def extract(self, request: RunRequest) -> JobRequirements:
        if len(request.job_posting) > MAX_POSTING_CHARS:
            logger.info(
                "Run %s: posting cut to %d characters for the model",
                request.run_id,
                MAX_POSTING_CHARS,
            )
        user = as_user_message(request.job_posting, self._reminder)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            output = await self._ask(user)
            if output is not None:
                return _as_requirements(request.run_id, output)
            logger.warning(
                "Run %s: the Reader's answer did not fit the expected shape (attempt %d of %d)",
                request.run_id,
                attempt,
                MAX_ATTEMPTS,
            )
        raise ChatModelError("The model's answer did not fit the expected shape")

    async def _ask(self, user: str) -> ReaderOutput | None:
        """One model call. `None` when the answer is not a valid `ReaderOutput`."""
        with chat_span(
            self._tracer,
            model=self._model.name,
            provider=self._model.provider,
            server_address=self._model.server_address,
            max_tokens=MAX_OUTPUT_TOKENS,
        ) as span:
            try:
                response = await self._agent.run(user, options=self._options)
            except AgentFrameworkException as exc:
                # Only the type: the framework's message may quote the request.
                # The cause is the SDK's own error (a timeout, a refused connection, a status);
                # it is what the span and the run's error should name.
                cause = exc.__cause__ or exc
                raise ChatModelError(
                    f"Could not reach the model: {type(cause).__name__}"
                ) from cause
            usage: Mapping[str, Any] = response.usage_details or {}
            record_token_usage(
                span,
                input_tokens=usage.get("input_token_count"),
                output_tokens=usage.get("output_token_count"),
            )
            try:
                value = response.value
            except (ValidationError, ValueError):
                return None
            return value if isinstance(value, ReaderOutput) else None


def as_user_message(job_posting: str, reminder: str) -> str:
    """Wrap the untrusted posting in tags it cannot close itself, so it stays data.

    The reminder comes last: a small model tends to obey whatever it read most recently.
    """
    posting = job_posting[:MAX_POSTING_CHARS]
    # Removing a tag can join the text around it into a new one, so repeat until none is left.
    while _POSTING_TAG.search(posting):
        posting = _POSTING_TAG.sub("", posting)
    return f"<job_posting>\n{posting}\n</job_posting>\n\n{reminder}"


def _as_requirements(run_id: str, output: ReaderOutput) -> JobRequirements:
    return JobRequirements(
        run_id=run_id,
        role_title=output.role_title,
        requirements=[
            JobRequirement(requirement=item.requirement, importance=item.importance)
            for item in output.requirements
        ],
    )
