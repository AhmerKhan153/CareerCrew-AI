"""Port for reading an uploaded file. Adapters decide where from (the Dapr `files` binding)."""

from typing import Protocol


class FileStoreError(Exception):
    """The file store could not be reached. Adapters raise this instead of their own errors."""


class FileStore(Protocol):
    async def read(self, key: str) -> bytes | None:
        """Return the file's bytes, `None` when there is no such file, or raise `FileStoreError`."""
        ...
