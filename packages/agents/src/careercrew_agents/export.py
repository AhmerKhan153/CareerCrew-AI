"""Writes the accepted changes into a copy of the resume file. Plain code: no model.

The original file is read from the file store, each accepted line is replaced in it, and the
copy is stored next to it under the run's ID. A change whose original line cannot be found in
the file is left out and reported, never guessed at.
"""

import logging
from typing import Protocol

from careercrew_contracts import (
    ApprovedResume,
    ChangeLog,
    ExportedResume,
    LineChange,
    TailoredResume,
)
from careercrew_ports import DocumentReadError, FileStore, ResumeWriter

logger = logging.getLogger(__name__)


class Exporter(Protocol):
    async def export(self, approved: ApprovedResume, resume_file: str) -> ExportedResume:
        """Write the accepted changes into a copy of `resume_file` and say where it is.

        Raises `DocumentReadError` when the file is missing or cannot be read, and
        `FileStoreError` when the file store cannot be reached.
        """
        ...


def tailored_file(run_id: str) -> str:
    """The name of a run's tailored file in the file store."""
    return f"tailored/{run_id}.docx"


def as_tailored(approved: ApprovedResume) -> TailoredResume:
    """The accepted changes as the run's tailored resume: new wordings, no originals."""
    changes = [LineChange(n=c.n, text=c.text, reason=c.reason) for c in approved.changes]
    return TailoredResume(
        run_id=approved.run_id,
        resume_id=approved.resume_id,
        round=approved.round,
        change_log=ChangeLog(changes=changes),
    )


class NoExport:
    """Writes no file. For tests and evals that are not about the file."""

    async def export(self, approved: ApprovedResume, resume_file: str) -> ExportedResume:
        return ExportedResume(run_id=approved.run_id, resume=as_tailored(approved))


class ResumeExporter:
    """Reads the resume file, lets the writer replace the accepted lines, stores the copy."""

    def __init__(self, files: FileStore, writer: ResumeWriter) -> None:
        self._files = files
        self._writer = writer

    async def export(self, approved: ApprovedResume, resume_file: str) -> ExportedResume:
        resume = as_tailored(approved)
        if not approved.changes:
            # Nothing was accepted: the file would be a copy of the original.
            return ExportedResume(run_id=approved.run_id, resume=resume)
        content = await self._files.read(resume_file)
        if content is None:
            raise DocumentReadError("The resume file was not found")
        replacements = [(change.original, change.text) for change in approved.changes]
        rewritten, missing = await self._writer.rewrite(content, replacements)
        not_in_file = [approved.changes[index].n for index in missing]
        name = tailored_file(approved.run_id)
        await self._files.write(name, rewritten)
        logger.info(
            "Run %s: wrote %s with %d of %d accepted changes",
            approved.run_id,
            name,
            len(replacements) - len(missing),
            len(replacements),
        )
        return ExportedResume(
            run_id=approved.run_id, resume=resume, docx_file=name, lines_not_in_file=not_in_file
        )
