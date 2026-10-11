"""Port for the Interview Coach: questions about what a resume does not show.

Adapters decide who answers: the Coach's own agent inside its service, or that service called
over A2A from the Worker.
"""

from typing import Protocol

from careercrew_contracts import CoachRequest, InterviewQuestions


class CoachError(Exception):
    """The Coach could not be asked or did not answer as agreed. Adapters raise this."""


class Coach(Protocol):
    async def questions(self, request: CoachRequest) -> InterviewQuestions:
        """Return interview questions for the request's gaps; none when there are no gaps.

        Raises `CoachError` when the Coach cannot be reached or its answer cannot be used,
        and `ChatModelError` where a model is called directly.
        """
        ...
