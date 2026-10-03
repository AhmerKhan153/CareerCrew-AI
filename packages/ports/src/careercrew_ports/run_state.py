"""Port for saving and reading a run's state. Adapters decide where (a Dapr state store)."""

from typing import Protocol

from careercrew_contracts import RunState


class RunStateError(Exception):
    """The state could not be saved or read. Adapters raise this instead of their own errors."""


class RunStateStore(Protocol):
    async def save(self, state: RunState) -> None:
        """Store the state under its run ID, replacing any earlier one, or raise `RunStateError`."""
        ...

    async def get(self, run_id: str) -> RunState | None:
        """Return the saved state, `None` when the run is unknown, or raise `RunStateError`."""
        ...
