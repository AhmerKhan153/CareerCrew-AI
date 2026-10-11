"""What the Coach does with one A2A message: a `CoachRequest` in, `InterviewQuestions` out.

The message's first data part must be a `CoachRequest`. Anything else is refused as invalid
parameters before the model is asked, with an error that quotes nothing of what was sent.
"""

import logging
import re

from a2a import helpers
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.utils.errors import InternalError, InvalidParamsError, UnsupportedOperationError
from pydantic import ValidationError

from careercrew_contracts import CoachRequest
from careercrew_ports import ChatModelError, Coach, CoachError
from careercrew_telemetry import Telemetry, Tracer, run_scope

logger = logging.getLogger(__name__)

MAX_REQUIREMENT_CHARS = 500

_RUN_ID = re.compile(r"[0-9a-f]{32}")


class CoachExecutor(AgentExecutor):
    """Answers each message with the questions of the `Coach` behind it."""

    def __init__(self, coach: Coach, tracer: Tracer | None = None) -> None:
        self._coach = coach
        self._tracer = tracer or Telemetry.disabled().tracer(__name__)

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        request = _request(context)
        with run_scope(request.run_id), self._tracer.start_as_current_span("coach questions"):
            try:
                questions = await self._coach.questions(request)
            except (ChatModelError, CoachError) as exc:
                # The adapters' messages name an error type only; safe to send to the caller.
                raise InternalError(message=str(exc)) from exc
            except Exception as exc:
                # Anything else is a bug here. The SDK would send its text to the caller, who
                # has not signed in, so only the type goes out; `from None` keeps it that way.
                logger.exception("The Coach failed on run %s", request.run_id)
                raise InternalError(message=f"The Coach failed: {type(exc).__name__}") from None
        await event_queue.enqueue_event(
            helpers.new_data_message(
                questions.model_dump(mode="json"), context_id=context.context_id
            )
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise UnsupportedOperationError(message="The Coach answers at once; nothing to cancel")


def _request(context: RequestContext) -> CoachRequest:
    parts = helpers.get_data_parts(context.message.parts) if context.message else []
    try:
        request = CoachRequest.model_validate(parts[0])
    except (IndexError, ValidationError):
        # `from None`: the validation message would quote what was sent.
        raise InvalidParamsError(
            message="The message must carry one CoachRequest as a JSON data part"
        ) from None
    # The contract leaves these open; a caller from the network gets limits. The run ID ends
    # up in log lines and each requirement is sent to the model and back to the caller.
    if not _RUN_ID.fullmatch(request.run_id):
        raise InvalidParamsError(message="run_id must be 32 lower-case hex characters")
    if any(len(gap.requirement) > MAX_REQUIREMENT_CHARS for gap in request.gaps):
        raise InvalidParamsError(
            message=f"A gap may be at most {MAX_REQUIREMENT_CHARS} characters long"
        )
    return request
