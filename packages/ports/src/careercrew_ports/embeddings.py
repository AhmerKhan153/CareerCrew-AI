"""Port for turning texts into vectors that can be compared by meaning.

Adapters pick the provider: an embedding model on Ollama locally, on Foundry in Azure.
"""

from collections.abc import Sequence
from typing import Protocol


class EmbeddingError(Exception):
    """The texts could not be embedded. Adapters raise this instead of their own errors."""


class Embedder(Protocol):
    @property
    def model(self) -> str:
        """The embedding model's name. Vectors from two models cannot be compared."""
        ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in the same order, or raise `EmbeddingError`."""
        ...
