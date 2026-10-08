"""Port for turning an uploaded document into text.

Adapters pick the provider: Docling locally, Document Intelligence in Azure.
"""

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
