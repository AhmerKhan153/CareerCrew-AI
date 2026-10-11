"""Docling adapter for the `DocumentReader` port. DOCX only for now.

Docling's light install reads Word files with plain parsing code. PDFs need its layout models
and PyTorch, which this project does not install yet.
"""

import asyncio
from io import BytesIO

from docling.datamodel.base_models import DocumentStream, InputFormat
from docling.document_converter import DocumentConverter
from docling.exceptions import ConversionError

from careercrew_ports import DocumentReadError

# The API accepts at most this much in one request; a resume is far smaller.
MAX_DOCUMENT_BYTES = 5 * 1024 * 1024

_DOCX = ".docx"


class DoclingDocumentReader:
    """Turns a DOCX file into Markdown: headings as `#` lines, list items as `-` lines."""

    def __init__(self) -> None:
        self._converter = DocumentConverter(allowed_formats=[InputFormat.DOCX])

    async def read(self, content: bytes, filename: str) -> str:
        if not filename.lower().endswith(_DOCX):
            raise DocumentReadError("Only DOCX files can be read for now")
        if len(content) > MAX_DOCUMENT_BYTES:
            raise DocumentReadError(f"The file is larger than {MAX_DOCUMENT_BYTES} bytes")
        # Parsing is ordinary blocking code; a thread keeps the service answering meanwhile.
        text = await asyncio.to_thread(self._convert, content)
        if not text.strip():
            raise DocumentReadError("The file has no text")
        return text

    def _convert(self, content: bytes) -> str:
        # Docling only needs a name to tell the format, so the caller's name is not passed on.
        stream = DocumentStream(name=f"resume{_DOCX}", stream=BytesIO(content))
        try:
            result = self._converter.convert(stream)
        except ConversionError:
            # `from None`: Docling's message describes the file.
            raise DocumentReadError("The file is not a DOCX document that can be read") from None
        return result.document.export_to_markdown()
