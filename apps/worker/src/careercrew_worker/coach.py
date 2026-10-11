"""A2A adapter for the `Coach` port: asks the Interview Coach service for questions.

The Coach is another agent, possibly built by someone else, so its answer is checked like any
input from outside: it must be `InterviewQuestions` for this run, with at most one question
for each gap that was asked about. Each call reads the Coach's Agent Card first, which tells
the client where and how to send the message; a card that points to another address is
refused.
"""

import logging
from urllib.parse import urlsplit

import httpx
from a2a import helpers
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.types import Role, SendMessageRequest
from pydantic import ValidationError

from careercrew_contracts import CoachRequest, InterviewQuestion, InterviewQuestions
from careercrew_ports import CoachError

logger = logging.getLogger(__name__)


class A2ACoach:
    """Sends a `CoachRequest` to the agent at `url` and returns its `InterviewQuestions`."""

    def __init__(self, http: httpx.AsyncClient, url: str) -> None:
        self._http = http
        self._url = url

    async def questions(self, request: CoachRequest) -> InterviewQuestions:
        if not request.gaps:
            return InterviewQuestions(run_id=request.run_id)  # nothing to ask about: no call
        answer = _answer(await self._send(request))
        if answer.run_id != request.run_id:
            raise CoachError("The Coach answered about another run")
        return answer.model_copy(update={"questions": _one_per_asked_gap(request, answer)})

    async def _send(self, request: CoachRequest) -> list[object]:
        message = helpers.new_data_message(request.model_dump(mode="json"), role=Role.ROLE_USER)
        parts: list[object] = []
        try:
            card = await A2ACardResolver(self._http, self._url).get_agent_card()
            if any(_origin(item.url) != _origin(self._url) for item in card.supported_interfaces):
                raise CoachError("The Coach's card sends messages to another address")
            client = await create_client(
                card, ClientConfig(streaming=False, httpx_client=self._http)
            )
            async for response in client.send_message(SendMessageRequest(message=message)):
                if response.HasField("message"):
                    parts += helpers.get_data_parts(response.message.parts)
        except CoachError:
            raise
        except Exception as exc:
            # Everything: the card and the answer come from another service, and the SDK
            # raises its own errors, httpx's, protobuf's or plain ones for what it cannot read.
            # Only the type is kept, because the text is the other side's.
            reason = type(exc).__name__
            logger.warning("Run %s: the Coach could not be asked: %s", request.run_id, reason)
            raise CoachError(f"Could not ask the Coach: {reason}") from None
        return parts


def _origin(url: str) -> tuple[str, str | None, int | None]:
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname, parsed.port


def _one_per_asked_gap(
    request: CoachRequest, answer: InterviewQuestions
) -> list[InterviewQuestion]:
    """The first question for each gap that was asked about; anything else is dropped."""
    asked = {gap.requirement for gap in request.gaps}
    kept: dict[str, InterviewQuestion] = {}
    for question in answer.questions:
        if question.gap in asked and question.gap not in kept:
            kept[question.gap] = question
    return list(kept.values())


def _answer(parts: list[object]) -> InterviewQuestions:
    try:
        return InterviewQuestions.model_validate(parts[0])
    except (IndexError, ValidationError):
        # `from None`: the validation message would quote the Coach's text.
        raise CoachError("The Coach's answer is not InterviewQuestions") from None
