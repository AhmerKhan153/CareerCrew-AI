"""Port for turning an uploaded document into text.

Adapters pick the provider: Docling locally, Document Intelligence in Azure.
"""

from collections.abc import Sequence
from typing import Protocol


class DocumentReadError(Exception):
    """The document could not be read. Adapters raise this instead of their own errors."""


class DocumentReader(Protocol):
    async def read(self, content: bytes, filename: str) -> str:
        """Return the document's text as Markdown, or raise `DocumentReadError`.

        `filename` only tells the format (`resume.docx`); nothing is opened by that name.
        The text is as untrusted as the file it came from.
        """
        ...


class ResumeWriter(Protocol):
    async def rewrite(
        self, content: bytes, replacements: Sequence[tuple[str, str]]
    ) -> tuple[bytes, list[int]]:
        """Return a copy of the document in which each `(old, new)` line is replaced.

        Everything else, layout included, stays as it is. The second value lists the positions
        in `replacements` whose old line was not found; those are left out. Raises
        `DocumentReadError` when the document cannot be read.
        """
        ...
