import asyncio
import hashlib
from collections.abc import Sequence

import pytest

from careercrew_agents.profile import (
    MAX_LINE_CHARS,
    MAX_LINES,
    MAX_SECTION_CHARS,
    ResumeProfiler,
    split_lines,
)
from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_ports import DocumentReadError, EmbeddingError

# What Docling makes of `apps/worker/tests/fixtures/sample_resume.docx`, shortened.
RESUME = """\
# Jane Doe

Backend engineer, Karachi.

## Experience

### Senior Engineer, Northwind Traders (2021 to 2026)

- Built and maintained REST APIs with FastAPI
- Managed PostgreSQL schema migrations

## Skills

Python, Docker, Kubernetes, Azure
"""


def test_paragraphs_and_list_items_become_numbered_lines_under_their_headings() -> None:
    job = "Jane Doe > Experience > Senior Engineer, Northwind Traders (2021 to 2026)"

    assert split_lines(RESUME) == [
        ResumeLine(n=0, section="Jane Doe", text="Backend engineer, Karachi."),
        ResumeLine(n=1, section=job, text="Built and maintained REST APIs with FastAPI"),
        ResumeLine(n=2, section=job, text="Managed PostgreSQL schema migrations"),
        ResumeLine(n=3, section="Jane Doe > Skills", text="Python, Docker, Kubernetes, Azure"),
    ]


def test_text_before_the_first_heading_has_no_section() -> None:
    assert split_lines("Jane Doe\n\n# Skills\nPython") == [
        ResumeLine(n=0, text="Jane Doe"),
        ResumeLine(n=1, section="Skills", text="Python"),
    ]


def test_every_kind_of_list_mark_is_removed_once() -> None:
    texts = [line.text for line in split_lines("* one\n+ two\n1. three\n2) four\n- - five")]

    assert texts == ["one", "two", "three", "four", "- five"]


def test_blank_lines_empty_items_and_table_rules_are_skipped() -> None:
    markdown = "\n   \n- \n| Skill | Years |\n|---|:--:|\n| Python | 8 |\n"

    assert [line.text for line in split_lines(markdown)] == ["| Skill | Years |", "| Python | 8 |"]


def test_a_heading_without_lines_under_it_adds_nothing() -> None:
    assert split_lines("# Jane Doe\n## Experience\n") == []
    assert split_lines("") == []


def test_long_lines_and_sections_are_cut() -> None:
    (line,) = split_lines(f"# {'s' * 300}\n{'x' * 900}")

    assert (len(line.section), len(line.text)) == (MAX_SECTION_CHARS, MAX_LINE_CHARS)


def test_a_hash_without_a_space_is_text_not_a_heading() -> None:
    assert split_lines("#hashtag") == [ResumeLine(n=0, text="#hashtag")]


FILE = "resumes/me.docx"
CONTENT = b"the bytes of a docx file"
RESUME_ID = hashlib.sha256(CONTENT).hexdigest()
MODEL = "nomic-embed-text"


class FakeFiles:
    def __init__(self, content: bytes | None = CONTENT) -> None:
        self._content = content
        self.keys: list[str] = []

    async def read(self, key: str) -> bytes | None:
        self.keys.append(key)
        return self._content


class FakeDocuments:
    def __init__(self, markdown: str = RESUME) -> None:
        self._markdown = markdown
        self.calls: list[tuple[bytes, str]] = []

    async def read(self, content: bytes, filename: str) -> str:
        self.calls.append((content, filename))
        return self._markdown


class FakeEmbedder:
    model = MODEL

    def __init__(self, error: Exception | None = None) -> None:
        self._error = error
        self.texts: list[list[str]] = []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self._error is not None:
            raise self._error
        self.texts.append(list(texts))
        return [[float(position)] for position in range(len(texts))]


class FakeStore:
    def __init__(self, stored: bool = False) -> None:
        self._stored = stored
        self.asked: list[tuple[str, str]] = []
        self.saved: list[tuple[object, ...]] = []

    async def has(self, resume_id: str, embedding_model: str) -> bool:
        self.asked.append((resume_id, embedding_model))
        return self._stored

    async def save(
        self,
        resume_id: str,
        resume_file: str,
        embedding_model: str,
        lines: Sequence[ResumeLine],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        self.saved.append((resume_id, resume_file, embedding_model, list(lines), list(vectors)))

    async def search(
        self, resume_id: str, vector: Sequence[float], k: int
    ) -> list[ResumeLineMatch]:
        raise AssertionError("the profiler does not search")


def _profile(
    files: FakeFiles | None = None,
    documents: FakeDocuments | None = None,
    embedder: FakeEmbedder | None = None,
    store: FakeStore | None = None,
) -> str:
    profiler = ResumeProfiler(
        files or FakeFiles(),
        documents or FakeDocuments(),
        embedder or FakeEmbedder(),
        store or FakeStore(),
    )
    return asyncio.run(profiler.profile(FILE))


def test_a_new_resume_is_read_split_embedded_and_stored_under_the_hash_of_its_bytes() -> None:
    files, documents, embedder, store = FakeFiles(), FakeDocuments(), FakeEmbedder(), FakeStore()

    assert _profile(files, documents, embedder, store) == RESUME_ID

    lines = split_lines(RESUME)
    assert files.keys == [FILE]
    assert documents.calls == [(CONTENT, FILE)]
    assert embedder.texts == [[line.text for line in lines]]
    assert store.asked == [(RESUME_ID, MODEL)]
    assert store.saved == [(RESUME_ID, FILE, MODEL, lines, [[0.0], [1.0], [2.0], [3.0]])]


def test_a_resume_that_is_already_stored_is_not_read_or_embedded_again() -> None:
    documents, embedder, store = FakeDocuments(), FakeEmbedder(), FakeStore(stored=True)

    assert _profile(documents=documents, embedder=embedder, store=store) == RESUME_ID

    assert (documents.calls, embedder.texts, store.saved) == ([], [], [])


def test_a_missing_file_is_an_error_before_anything_else_happens() -> None:
    store = FakeStore()

    with pytest.raises(DocumentReadError, match="not found"):
        _profile(files=FakeFiles(content=None), store=store)

    assert store.asked == []


@pytest.mark.parametrize(
    ("markdown", "message"),
    [("# Only a heading", "no lines"), ("line\n" * (MAX_LINES + 1), "more than")],
)
def test_no_lines_or_too_many_lines_is_an_error_and_nothing_is_embedded(
    markdown: str, message: str
) -> None:
    embedder, store = FakeEmbedder(), FakeStore()

    with pytest.raises(DocumentReadError, match=message):
        _profile(documents=FakeDocuments(markdown), embedder=embedder, store=store)

    assert (embedder.texts, store.saved) == ([], [])


def test_a_failed_embedding_is_passed_on_and_nothing_is_stored() -> None:
    store = FakeStore()

    with pytest.raises(EmbeddingError, match="down"):
        _profile(embedder=FakeEmbedder(error=EmbeddingError("down")), store=store)

    assert store.saved == []
