"""Port for queueing a tailoring run. Adapters decide how (Dapr pub/sub in every environment)."""

from typing import Protocol

from careercrew_contracts import ApprovalDecision, RunRequest


class JobPublishError(Exception):
    """The run could not be queued. Adapters raise this instead of their own errors."""


class JobPublisher(Protocol):
    async def publish(self, request: RunRequest) -> None:
        """Queue the run for the Worker, or raise `JobPublishError`."""
        ...

    async def publish_decision(self, decision: ApprovalDecision) -> None:
        """Queue the owner's decision on a waiting run, or raise `JobPublishError`."""
        ...
