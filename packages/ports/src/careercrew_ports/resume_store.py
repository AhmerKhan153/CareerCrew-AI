"""Port for keeping a resume's lines with their vectors and searching them by meaning.

Adapters decide where: the MongoDB API (DocumentDB locally, Azure DocumentDB in Azure).
"""

from collections.abc import Sequence
from typing import Protocol

from careercrew_contracts import ResumeLine, ResumeLineMatch


class ResumeStoreError(Exception):
    """The store could not be reached. Adapters raise this instead of their own errors."""


class ResumeStore(Protocol):
    async def has(self, resume_id: str, embedding_model: str) -> bool:
        """Whether the resume is stored with vectors from this model.

        Raises `ResumeStoreError` when the store cannot be reached.
        """
        ...

    async def save(
        self,
        resume_id: str,
        resume_file: str,
        embedding_model: str,
        lines: Sequence[ResumeLine],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        """Store the lines, each with the vector at the same position, replacing earlier ones.

        Raises `ValueError` when the two differ in length and `ResumeStoreError` when the
        store cannot be reached.
        """
        ...

    async def search(
        self, resume_id: str, vector: Sequence[float], k: int
    ) -> list[ResumeLineMatch]:
        """Return the resume's `k` lines closest to `vector`, closest first.

        Raises `ResumeStoreError` when the store cannot be reached.
        """
        ...

    async def get_line(self, resume_id: str, n: int) -> ResumeLine | None:
        """Return line `n` of the resume, or None when there is no such resume or line.

        Raises `ResumeStoreError` when the store cannot be reached.
        """
        ...
