"""Dapr adapter for the `RunStateStore` port: reads and writes through the sidecar's HTTP API."""

from urllib.parse import quote

import httpx
from pydantic import ValidationError

from careercrew_contracts import RunState
from careercrew_dapr.sidecar import dapr_error_code
from careercrew_ports import RunStateError


class DaprRunStateStore:
    """Keeps run state in a Dapr state store component; the sidecar picks the database."""

    def __init__(self, client: httpx.AsyncClient, store: str) -> None:
        self._client = client
        self._path = f"/v1.0/state/{store}"

    @property
    def url(self) -> str:
        return f"{str(self._client.base_url).rstrip('/')}{self._path}"

    async def save(self, state: RunState) -> None:
        item = {"key": _key(state.run_id), "value": state.model_dump(mode="json")}
        try:
            response = await self._client.post(self._path, json=[item])
        except httpx.HTTPError as exc:
            raise RunStateError(
                f"Could not reach Dapr to save run {state.run_id}: {type(exc).__name__}"
            ) from exc
        _raise_for_error(response, f"save run {state.run_id}")

    async def get(self, run_id: str) -> RunState | None:
        try:
            response = await self._client.get(f"{self._path}/{quote(_key(run_id), safe='')}")
        except httpx.HTTPError as exc:
            raise RunStateError(
                f"Could not reach Dapr to read run {run_id}: {type(exc).__name__}"
            ) from exc
        _raise_for_error(response, f"read run {run_id}")
        if response.status_code == httpx.codes.NO_CONTENT or not response.content:
            return None
        try:
            return RunState.model_validate_json(response.content)
        except ValidationError:
            # `from None`: pydantic's message quotes the stored value, which must not reach logs.
            raise RunStateError(
                f"The state saved for run {run_id} is not a valid RunState"
            ) from None


def _key(run_id: str) -> str:
    """The store is shared (`keyPrefix: none`), so run state gets its own namespace."""
    return f"run:{run_id}"


def _raise_for_error(response: httpx.Response, action: str) -> None:
    if response.is_error:
        raise RunStateError(
            f"Dapr refused to {action}: HTTP {response.status_code} {dapr_error_code(response)}"
        )
