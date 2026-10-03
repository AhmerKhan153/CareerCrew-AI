"""Dapr adapter for the `JobPublisher` port: publishes through the sidecar's HTTP API."""

import httpx

from careercrew_contracts import RunRequest
from careercrew_ports import JobPublishError


class DaprJobPublisher:
    """Publishes runs to a Dapr pub/sub component; the sidecar picks the broker."""

    def __init__(self, client: httpx.AsyncClient, pubsub: str, topic: str) -> None:
        self._client = client
        self._path = f"/v1.0/publish/{pubsub}/{topic}"

    async def publish(self, request: RunRequest) -> None:
        try:
            response = await self._client.post(self._path, json=request.model_dump(mode="json"))
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise JobPublishError(f"Could not queue run {request.run_id}") from exc
