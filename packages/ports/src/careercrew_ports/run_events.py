"""Port for the log of what happened in a run, kept for whoever watches the run live.

Adapters decide where (a Dapr state store). The Worker appends; the API reads.

What a reader may rely on:

- The log is a view for people, not the record of the run. `RunState` says whether a run has
  ended: an ending event can be missing (the Worker died after saving the state, or the run
  failed in a way that is not reported as an event).
- A run that is delivered again starts a new attempt in the same log: another "run started",
  then only the steps that had not finished. Steps that finished earlier stay finished; a
  step that had started and not finished is no longer running.
"""

from typing import Protocol

from careercrew_contracts import RunEvent


class RunEventError(Exception):
    """The log could not be written or read. Adapters raise this instead of their own errors."""


class RunEventLog(Protocol):
    async def append(self, event: RunEvent) -> None:
        """Add the event to the end of its run's log, or raise `RunEventError`."""
        ...

    async def read(self, run_id: str) -> list[RunEvent]:
        """Return the run's events, oldest first; none for an unknown run.

        Raises `RunEventError` when the log cannot be read.
        """
        ...
