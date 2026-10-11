"""Dapr adapter for the `RunEventLog` port: one list per run in a Dapr state store.

Appending reads the list, adds the event and writes it back: two calls to the sidecar for
each event, about forty a run. That is safe as long as one Worker handles a run at a time,
which the queue ensures; there is no concurrency check. Logs are never deleted.
"""

from urllib.parse import quote

import httpx
from pydantic import TypeAdapter, ValidationError

from careercrew_contracts import RunEvent, RunEventType
from careercrew_dapr.sidecar import dapr_error_code
from careercrew_ports import RunEventError

# A run of seven steps and three rounds has about thirty; a run that keeps being delivered
# again must not grow its log without end.
MAX_EVENTS = 300

_EVENTS = TypeAdapter(list[RunEvent])
_ENDINGS = frozenset({RunEventType.RUN_FINISHED, RunEventType.RUN_ERROR})


class DaprRunEventLog:
    """Keeps each run's events under one key of a Dapr state store component."""

    def __init__(self, client: httpx.AsyncClient, store: str) -> None:
        self._client = client
        self._path = f"/v1.0/state/{store}"

    async def append(self, event: RunEvent) -> None:
        events = await self.read(event.run_id)
        # A full log still takes the event that says how the run ended.
        if len(events) >= MAX_EVENTS and event.type not in _ENDINGS:
            return
        value = _EVENTS.dump_python([*events, event], mode="json")
        try:
            response = await self._client.post(
                self._path, json=[{"key": _key(event.run_id), "value": value}]
            )
        except httpx.HTTPError as exc:
            raise RunEventError(
                f"Could not reach Dapr to save an event of run {event.run_id}: {type(exc).__name__}"
            ) from exc
        _raise_for_error(response, f"save an event of run {event.run_id}")

    async def read(self, run_id: str) -> list[RunEvent]:
        try:
            response = await self._client.get(f"{self._path}/{quote(_key(run_id), safe='')}")
        except httpx.HTTPError as exc:
            raise RunEventError(
                f"Could not reach Dapr to read the events of run {run_id}: {type(exc).__name__}"
            ) from exc
        _raise_for_error(response, f"read the events of run {run_id}")
        if response.status_code == httpx.codes.NO_CONTENT or not response.content:
            return []
        try:
            return _EVENTS.validate_json(response.content)
        except ValidationError:
            # `from None`: pydantic's message quotes the stored value.
            raise RunEventError(f"The events saved for run {run_id} are not valid") from None


def _key(run_id: str) -> str:
    """The store is shared (`keyPrefix: none`), so events get their own namespace."""
    return f"events:{run_id}"


def _raise_for_error(response: httpx.Response, action: str) -> None:
    if response.is_error:
        raise RunEventError(
            f"Dapr refused to {action}: HTTP {response.status_code} {dapr_error_code(response)}"
        )
