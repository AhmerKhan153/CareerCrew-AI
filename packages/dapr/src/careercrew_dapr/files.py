"""Dapr adapter for the `FileStore` port: reads and writes through an output binding (`files`).

The sidecar picks the storage: Azurite locally, Blob Storage in Azure.
"""

import base64

import httpx

from careercrew_dapr.sidecar import dapr_error_code
from careercrew_ports import FileStoreError

# Dapr answers a missing blob with HTTP 500 and its general binding error code; only the
# message tells it apart from an outage (seen with Dapr's Blob Storage binding, 9 Oct 2026).
_MISSING = "blob not found"


class DaprFileStore:
    """Reads and writes files through a Dapr binding component."""

    def __init__(self, client: httpx.AsyncClient, binding: str) -> None:
        self._client = client
        self._path = f"/v1.0/bindings/{binding}"

    async def read(self, key: str) -> bytes | None:
        body = {"operation": "get", "metadata": {"blobName": key}}
        try:
            response = await self._client.post(self._path, json=body)
        except httpx.HTTPError as exc:
            raise FileStoreError(
                f"Could not reach Dapr to read a file: {type(exc).__name__}"
            ) from exc
        if response.is_error:
            if _is_missing(response):
                return None
            raise FileStoreError(
                f"Dapr refused to read a file: HTTP {response.status_code} "
                f"{dapr_error_code(response)}"
            )
        return response.content

    async def write(self, key: str, content: bytes) -> None:
        # The binding takes the bytes as Base64 text (`decodeBase64` in the component).
        body = {
            "operation": "create",
            "metadata": {"blobName": key},
            "data": base64.b64encode(content).decode("ascii"),
        }
        try:
            response = await self._client.post(self._path, json=body)
        except httpx.HTTPError as exc:
            raise FileStoreError(
                f"Could not reach Dapr to write a file: {type(exc).__name__}"
            ) from exc
        if response.is_error:
            raise FileStoreError(
                f"Dapr refused to write a file: HTTP {response.status_code} "
                f"{dapr_error_code(response)}"
            )


def _is_missing(response: httpx.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        return False
    message = body.get("message") if isinstance(body, dict) else None
    return isinstance(message, str) and message.endswith(_MISSING)
