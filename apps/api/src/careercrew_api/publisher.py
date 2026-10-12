"""Dapr adapter for the `JobPublisher` port: publishes through the sidecar's HTTP API."""

import httpx

from careercrew_contracts import ApprovalDecision, RunRequest
from careercrew_dapr import dapr_error_code
from careercrew_ports import JobPublishError


class DaprJobPublisher:
    """Publishes runs to a Dapr pub/sub component; the sidecar picks the broker."""

    def __init__(
        self, client: httpx.AsyncClient, pubsub: str, topic: str, decisions_topic: str
    ) -> None:
        self._client = client
        self._path = f"/v1.0/publish/{pubsub}/{topic}"
        self._decisions_path = f"/v1.0/publish/{pubsub}/{decisions_topic}"

    @property
    def url(self) -> str:
        return f"{str(self._client.base_url).rstrip('/')}{self._path}"

    async def publish(self, request: RunRequest) -> None:
        try:
            response = await self._client.post(self._path, json=request.model_dump(mode="json"))
        except httpx.HTTPError as exc:
            raise JobPublishError(
                f"Could not reach Dapr to queue run {request.run_id}: {type(exc).__name__}"
            ) from exc
        if response.is_error:
            raise JobPublishError(
                f"Dapr refused run {request.run_id}: "
                f"HTTP {response.status_code} {dapr_error_code(response)}"
            )

    async def publish_decision(self, decision: ApprovalDecision) -> None:
        try:
            response = await self._client.post(
                self._decisions_path, json=decision.model_dump(mode="json")
            )
        except httpx.HTTPError as exc:
            raise JobPublishError(
                f"Could not reach Dapr to queue the decision on run {decision.run_id}: "
                f"{type(exc).__name__}"
            ) from exc
        if response.is_error:
            raise JobPublishError(
                f"Dapr refused the decision on run {decision.run_id}: "
                f"HTTP {response.status_code} {dapr_error_code(response)}"
            )
