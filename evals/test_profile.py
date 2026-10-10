"""Eval for the Profile step: a real resume, the live embedding model and the local DocumentDB.

Run with `make eval`. Not part of `make check`: it needs the local stack (`make up`,
`make models`) and the database address in `DOCUMENTDB_URI`, exported in the shell (the value
of `documentdb-uri` in `secrets/local.json`). It works in its own database and drops it
afterwards.
"""

import asyncio
import os
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import NamedTuple

import pytest

from careercrew_agents import ResumeProfiler
from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_documentdb import MongoResumeStore, open_database
from careercrew_documentdb.resume_store import LINES
from careercrew_worker.documents import DoclingDocumentReader
from careercrew_worker.embeddings import OpenAIEmbedder
from careercrew_worker.model import open_model_client
from careercrew_worker.settings import load_settings

SAMPLE = Path(__file__).resolve().parents[1] / "apps/worker/tests/fixtures/sample_resume.docx"
RESUME_FILE = "resumes/sample_resume.docx"
DATABASE = "careercrew_eval"

REQUIREMENT = "Experience with PostgreSQL database migrations"
EXPECTED = "Managed PostgreSQL schema migrations with zero downtime"

# Another person's resume in the same collection, with a line even closer to the requirement.
OTHER_RESUME = "another-resume"
OTHER_LINE = ResumeLine(
    n=0, section="Experience", text="Experience with PostgreSQL database migrations at a bank"
)


class Outcome(NamedTuple):
    stored: bool
    stored_again: bool
    line_count: int
    matches: list[ResumeLineMatch]
    other_matches: list[ResumeLineMatch]


class _OneFile:
    """A `FileStore` that holds the sample resume only."""

    async def read(self, key: str) -> bytes | None:
        return SAMPLE.read_bytes() if key == RESUME_FILE else None


class _CountingStore(MongoResumeStore):
    saves = 0

    async def save(
        self,
        resume_id: str,
        resume_file: str,
        embedding_model: str,
        lines: Sequence[ResumeLine],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        self.saves += 1
        await super().save(resume_id, resume_file, embedding_model, lines, vectors)


@cache
def _outcome() -> Outcome:
    """Store the sample resume twice and search it once, all in one session."""
    uri = os.environ.get("DOCUMENTDB_URI")
    if not uri:
        pytest.fail("Set DOCUMENTDB_URI to the local DocumentDB address (see .env.example)")
    settings = load_settings()

    async def run() -> Outcome:
        async with (
            open_model_client(
                base_url=settings.model_base_url, timeout_seconds=settings.model_timeout_seconds
            ) as client,
            open_database(uri, DATABASE) as database,
        ):
            await database.client.drop_database(DATABASE)  # left over from a stopped eval
            embedder = OpenAIEmbedder(client, settings.embedding_model, settings.model_provider)
            store = _CountingStore(database)
            profiler = ResumeProfiler(_OneFile(), DoclingDocumentReader(), embedder, store)
            try:
                resume_id = await profiler.profile(RESUME_FILE)
                stored = await store.has(resume_id, embedder.model)
                await profiler.profile(RESUME_FILE)
                stored_again = store.saves != 1
                await store.save(
                    OTHER_RESUME,
                    "resumes/other.docx",
                    embedder.model,
                    [OTHER_LINE],
                    await embedder.embed([OTHER_LINE.text]),
                )
                [query] = await embedder.embed([REQUIREMENT])
                return Outcome(
                    stored=stored,
                    stored_again=stored_again,
                    line_count=await database[LINES].count_documents({"resume_id": resume_id}),
                    matches=await store.search(resume_id, query, k=3),
                    other_matches=await store.search(OTHER_RESUME, query, k=1),
                )
            finally:
                await database.client.drop_database(DATABASE)

    return asyncio.run(run())


def test_the_resume_is_stored_once_with_every_line() -> None:
    outcome = _outcome()

    assert outcome.stored
    assert outcome.line_count == 9
    assert not outcome.stored_again


def test_a_requirement_finds_the_line_that_answers_it() -> None:
    best, *rest = _outcome().matches

    assert best.line.text == EXPECTED
    assert best.line.section.endswith("Senior Engineer, Northwind Traders (2021 to 2026)")
    assert len(rest) == 2
    assert all(best.score >= match.score for match in rest)


def test_a_search_stays_inside_one_resume() -> None:
    outcome = _outcome()

    # The other resume's line is there and can be found, but not through this resume's ID.
    assert [match.line.text for match in outcome.other_matches] == [OTHER_LINE.text]
    assert OTHER_LINE.text not in [match.line.text for match in outcome.matches]
