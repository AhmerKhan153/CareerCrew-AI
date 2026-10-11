"""An agent with no tools whose answer must fit one fixed shape.

The Reader, the Tailor and the Critic all read text a stranger wrote (a posting, a resume)
and are built the same way: an Agent Framework agent without tools, an answer the model must
give as one Pydantic model, one more try when it does not, and a `chat` span around each
call. Whatever the text talks the model into, only that shape can come back.
"""

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from agent_framework import Agent, SupportsChatGetResponse
from agent_framework.exceptions import AgentFrameworkException
from pydantic import BaseModel, ValidationError

from careercrew_ports import ChatModelError
from careercrew_telemetry import Telemetry, Tracer, chat_span, record_token_usage

logger = logging.getLogger(__name__)

# A small model sometimes answers outside the shape; one more try usually fixes it.
MAX_ATTEMPTS = 2
# The same question gets the same answer. Without it a local model was seen to answer one way
# on the first call and another way after (measured on 2026-10-11 with `phi4-mini`). Each
# further attempt adds one, or it would only get the first answer again.
SEED = 0


@dataclass(frozen=True)
class AgentPrompt:
    """The two prompt texts around the untrusted text: the task before it, a reminder after it.

    The reminder comes last: a small model tends to obey whatever it read most recently.
    """

    system: str
    reminder: str


@dataclass(frozen=True)
class ModelInfo:
    """What a trace says about the model behind the agent. Names only."""

    name: str
    provider: str
    server_address: str | None = None


class StructuredAgent[T: BaseModel]:
    """Asks a model one question at a time and accepts only an answer that is a `shape`."""

    def __init__(
        self,
        client: SupportsChatGetResponse[Any],
        *,
        name: str,
        instructions: str,
        shape: type[T],
        model: ModelInfo,
        max_output_tokens: int,
        reasoning_effort: str | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        # No `tools`: an agent that reads untrusted text must have nothing to call.
        self._agent = Agent(client=client, name=name, instructions=instructions)
        self._name = name
        self._shape = shape
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._tracer = tracer or Telemetry.disabled().tracer(__name__)
        self._options: dict[str, Any] = {
            "response_format": shape,
            "max_tokens": max_output_tokens,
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

    async def ask(self, user: str, *, run_id: str) -> T:
        """Return the model's answer to `user` as a `shape`.

        Raises `ChatModelError` when the model cannot be reached, or when its answer does not
        fit the shape after `MAX_ATTEMPTS` tries. The error never quotes the answer.
        """
        for attempt in range(1, MAX_ATTEMPTS + 1):
            answer = await self._ask_once(user, seed=SEED + attempt - 1)
            if answer is not None:
                return answer
            logger.warning(
                "Run %s: the %s agent's answer did not fit the expected shape (attempt %d of %d)",
                run_id,
                self._name,
                attempt,
                MAX_ATTEMPTS,
            )
        raise ChatModelError("The model's answer did not fit the expected shape")

    async def _ask_once(self, user: str, *, seed: int) -> T | None:
        """One model call. `None` when the answer is not a valid `shape`."""
        with chat_span(
            self._tracer,
            model=self._model.name,
            provider=self._model.provider,
            server_address=self._model.server_address,
            max_tokens=self._max_output_tokens,
        ) as span:
            try:
                response = await self._agent.run(user, options={**self._options, "seed": seed})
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
            return value if isinstance(value, self._shape) else None


def delimited(tag: str, text: str) -> str:
    """Wrap untrusted `text` in `<tag>` ... `</tag>` so that it cannot close the tag itself.

    Anything a model could read as the tag is removed from the text first (`strip_tag`).
    """
    return f"<{tag}>\n{strip_tag(tag, text)}\n</{tag}>"


def strip_tag(tag: str, text: str) -> str:
    """Remove every form of `<tag>` from untrusted `text` (see `strip_tags`)."""
    return strip_tags((tag,), text)


def strip_tags(tags: Sequence[str], text: str) -> str:
    """Remove every form of each of `tags` from untrusted `text`.

    Opening or closing, in any case, with spaces, slashes or attributes inside the brackets,
    and also one whose closing bracket is missing. Removing one can join the text around it
    into a new one, of the same tag or of another in `tags`, so all of them are removed
    together and that is repeated until none is left.
    """
    names = "|".join(re.escape(tag) for tag in tags)
    pattern = re.compile(rf"<[\s/\\]*(?:{names})\b(?:[^<>]*>)?", re.IGNORECASE)
    while pattern.search(text):
        text = pattern.sub("", text)
    return text
