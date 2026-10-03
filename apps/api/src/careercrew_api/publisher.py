"""Dapr adapter for the `JobPublisher` port: publishes through the sidecar's HTTP API."""

import httpx

from careercrew_contracts import RunRequest
from careercrew_ports import JobPublishError


class DaprJobPublisher:
    """Publishes runs to a Dapr pub/sub component; the sidecar picks the broker."""

    def __init__(self, client: httpx.AsyncClient, pubsub: str, topic: str) -> None:
        self._client = client
        self._path = f"/v1.0/publish/{pubsub}/{topic}"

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
                f"HTTP {response.status_code} {_dapr_error_code(response)}"
            )


def _dapr_error_code(response: httpx.Response) -> str:
    """Dapr's own error code (e.g. `ERR_PUBSUB_NOT_FOUND`), never the request body."""
    try:
        body = response.json()
    except ValueError:
        return "(no error code)"
    code = body.get("errorCode") if isinstance(body, dict) else None
    return code if isinstance(code, str) else "(no error code)"
