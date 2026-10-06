"""The error a workflow checkpoint store raises when it cannot be reached.

The store's interface is Agent Framework's `CheckpointStorage` (ADR-0007); only this error is
ours, so that app code can tell an outage apart without importing an adapter.
"""


class CheckpointStoreError(Exception):
    """The checkpoints could not be read or written right now. Trying again later may work."""
