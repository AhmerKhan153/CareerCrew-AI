"""python-docx adapter for the `ResumeWriter` port: replaces lines inside a DOCX file.

The file is opened, the paragraph whose text is the old line gets the new text, and the file
is saved again; styles, lists, tables and everything not replaced stay as they are. A line is
found by its text, compared without regard to spacing, in the body and in table cells. A line
that is not found, or that holds a link or a field, is left as it is and reported.
"""

import asyncio
import re
from collections.abc import Iterator, Sequence
from io import BytesIO
from zipfile import BadZipFile

import docx
from docx.document import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.text.paragraph import Paragraph

from careercrew_ports import DocumentReadError

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class DocxResumeWriter:
    """Writes accepted wordings into a copy of the resume's DOCX file."""

    async def rewrite(
        self, content: bytes, replacements: Sequence[tuple[str, str]]
    ) -> tuple[bytes, list[int]]:
        # python-docx is ordinary blocking code; a thread keeps the service answering meanwhile.
        return await asyncio.to_thread(_rewrite, content, list(replacements))


def _rewrite(content: bytes, replacements: list[tuple[str, str]]) -> tuple[bytes, list[int]]:
    try:
        document = docx.Document(BytesIO(content))
    except (BadZipFile, KeyError, ValueError, SyntaxError, PackageNotFoundError):
        # `from None`: the library's message describes the file. `SyntaxError` is what the
        # XML parser raises for a file whose parts are damaged.
        raise DocumentReadError("The file is not a DOCX document that can be read") from None
    # Every line is looked for in the file as it was, before anything is written: a new
    # wording must never be mistaken for another line's original.
    free = list(_paragraphs(document))
    found: list[tuple[Paragraph, str]] = []
    missing: list[int] = []
    for index, (old, new) in enumerate(replacements):
        wanted, text = _spaced(old), _printable(new)
        target = next((p for p in free if wanted and _spaced(p.text) == wanted), None)
        if target is None or not text or not _is_plain(target):
            missing.append(index)
            continue
        free.remove(target)
        found.append((target, text))
    for paragraph, text in found:
        _set_text(paragraph, text)
    rewritten = BytesIO()
    document.save(rewritten)
    return rewritten.getvalue(), missing


def _paragraphs(document: Document) -> Iterator[Paragraph]:
    """Every paragraph a resume line can be in: the body's, then those in table cells."""
    yield from document.paragraphs
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def _set_text(paragraph: Paragraph, text: str) -> None:
    """Give the paragraph a new text in the look of its first piece of text.

    A paragraph is made of runs, pieces with their own font and style. The first keeps its
    formatting and gets all of the new text; the others are emptied.
    """
    runs = paragraph.runs
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


def _is_plain(paragraph: Paragraph) -> bool:
    """Whether all of the paragraph's text is in its runs.

    Text inside a link or a field is part of `paragraph.text` but not of its runs. Such a
    paragraph is left alone: replacing its runs would leave the link's text standing next to
    the new wording.
    """
    return _spaced("".join(run.text for run in paragraph.runs)) == _spaced(paragraph.text)


def _printable(text: str) -> str:
    """The text without characters a DOCX file cannot hold (it is XML): control characters."""
    return _CONTROL.sub("", text).strip()


def _spaced(text: str) -> str:
    return " ".join(text.split())
