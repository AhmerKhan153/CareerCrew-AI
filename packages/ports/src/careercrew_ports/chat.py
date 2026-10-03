"""Port for one model call. Adapters pick the provider (Ollama locally, Foundry in Azure)."""

from typing import Protocol


class ChatModelError(Exception):
    """The model call failed. Adapters raise this instead of their own errors."""


class ChatModel(Protocol):
    async def complete(self, *, system: str, user: str) -> str:
        """Return the reply to `user` under the `system` prompt, or raise `ChatModelError`."""
        ...
