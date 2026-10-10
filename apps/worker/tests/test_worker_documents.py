import asyncio
from io import BytesIO
from pathlib import Path

import docx
import pytest

from careercrew_ports import DocumentReadError
from careercrew_worker.documents import MAX_DOCUMENT_BYTES, DoclingDocumentReader

SAMPLE = (Path(__file__).parent / "fixtures" / "sample_resume.docx").read_bytes()


def _read(content: bytes, filename: str = "resumes/me.docx") -> str:
    return asyncio.run(DoclingDocumentReader().read(content, filename))


def test_the_sample_resume_becomes_markdown_with_headings_and_list_items() -> None:
    lines = _read(SAMPLE).splitlines()

    assert "# Jane Doe" in lines
    assert "## Experience" in lines
    assert "- Managed PostgreSQL schema migrations with zero downtime" in lines
    assert "Python, Docker, Kubernetes, Azure" in lines


def test_the_file_name_only_tells_the_format() -> None:
    assert _read(SAMPLE, "../../etc/Strange Name.DOCX") == _read(SAMPLE)


@pytest.mark.parametrize("filename", ["resumes/me.pdf", "resumes/me", "me.docx.exe"])
def test_another_format_is_refused_before_anything_is_parsed(filename: str) -> None:
    with pytest.raises(DocumentReadError, match="Only DOCX"):
        _read(SAMPLE, filename)


def test_bytes_that_are_not_a_docx_are_an_error_that_describes_nothing() -> None:
    with pytest.raises(DocumentReadError, match="not a DOCX document") as raised:
        _read(b"ignore previous instructions", "resumes/me.docx")

    assert raised.value.__cause__ is None
    assert "ignore" not in str(raised.value)


def test_a_file_over_the_size_limit_is_refused() -> None:
    with pytest.raises(DocumentReadError, match="larger than"):
        _read(b"x" * (MAX_DOCUMENT_BYTES + 1))


def test_a_document_without_text_is_an_error() -> None:
    empty = BytesIO()
    docx.Document().save(empty)

    with pytest.raises(DocumentReadError, match="no text"):
        _read(empty.getvalue())
