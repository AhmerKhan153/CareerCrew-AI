"""Turns a resume file into stored, searchable lines. Plain code: no model reads the resume;
the only model here turns each line into a vector.

A line is one paragraph, list item or table row. Headings are not lines: they become the
`section` of the lines under them, joined from the outermost in (`Experience > Engineer, Acme`),
so a line still says where it stood once it is stored on its own.
"""

import hashlib
import logging
import re
from typing import Protocol

from careercrew_contracts import ResumeLine
from careercrew_ports import DocumentReader, DocumentReadError, Embedder, FileStore, ResumeStore

logger = logging.getLogger(__name__)

# Far more than a resume has; a file with more is not one, and every line costs an embedding.
MAX_LINES = 400

# A resume line is a sentence or two; longer text is cut so one line cannot flood a prompt.
MAX_LINE_CHARS = 500
MAX_SECTION_CHARS = 200

_HEADING = re.compile(r"(#{1,6})\s+(.*)")
_LIST_MARK = re.compile(r"(?:[-*+]|\d{1,3}[.)])\s+")
_TABLE_RULE = re.compile(r"[|:\-\s]+")


def split_lines(markdown: str) -> list[ResumeLine]:
    """The resume's lines in reading order, numbered from 0. Empty when there is no text."""
    lines: list[ResumeLine] = []
    headings: dict[int, str] = {}
    for raw in markdown.splitlines():
        text = raw.strip()
        if not text or _TABLE_RULE.fullmatch(text):
            continue
        heading = _HEADING.fullmatch(text)
        if heading:
            level = len(heading.group(1))
            # A new heading ends every heading at its own level or deeper.
            headings = {at: title for at, title in headings.items() if at < level}
            headings[level] = heading.group(2).strip()
            continue
        text = _LIST_MARK.sub("", text, count=1).strip()
        if text:
            section = " > ".join(headings[at] for at in sorted(headings))
            lines.append(
                ResumeLine(
                    n=len(lines),
                    section=section[:MAX_SECTION_CHARS],
                    text=text[:MAX_LINE_CHARS],
                )
            )
    return lines


class Profiler(Protocol):
    async def profile(self, resume_file: str) -> str:
        """Make sure the resume is stored with its vectors and return its resume ID.

        Raises `DocumentReadError` when there is no such file or no usable text in it, and
        passes on what the ports raise when a file store, model or database cannot be reached.
        """
        ...


class ResumeProfiler:
    """File -> text -> lines -> vectors -> store. A resume that is already stored is left alone."""

    def __init__(
        self, files: FileStore, documents: DocumentReader, embedder: Embedder, store: ResumeStore
    ) -> None:
        self._files = files
        self._documents = documents
        self._embedder = embedder
        self._store = store

    async def profile(self, resume_file: str) -> str:
        content = await self._files.read(resume_file)
        if content is None:
            raise DocumentReadError("The resume file was not found")
        # The same bytes always give the same ID, so a resume is read and embedded once.
        resume_id = hashlib.sha256(content).hexdigest()
        model = self._embedder.model
        if await self._store.has(resume_id, model):
            logger.info("Resume %s is already stored; not reading it again", resume_id)
            return resume_id

        lines = split_lines(await self._documents.read(content, resume_file))
        if not lines:
            raise DocumentReadError("The resume has no lines of text")
        if len(lines) > MAX_LINES:
            raise DocumentReadError(f"The resume has more than {MAX_LINES} lines")
        vectors = await self._embedder.embed([line.text for line in lines])
        await self._store.save(resume_id, resume_file, model, lines, vectors)
        logger.info("Stored resume %s: %d lines", resume_id, len(lines))
        return resume_id
