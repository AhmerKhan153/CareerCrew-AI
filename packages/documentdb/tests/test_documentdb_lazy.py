import asyncio
from collections.abc import Sequence

import pytest

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_documentdb import LazyResumeStore
from careercrew_ports import ResumeStore, ResumeStoreError

LINE = ResumeLine(n=0, text="Jane Doe")
MATCH = ResumeLineMatch(line=LINE, score=0.5)


class FakeStore:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    async def has(self, resume_id: str, embedding_model: str) -> bool:
        self.calls.append(("has", resume_id, embedding_model))
        return True

    async def save(
        self,
        resume_id: str,
        resume_file: str,
        embedding_model: str,
        lines: Sequence[ResumeLine],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        self.calls.append(("save", resume_id, resume_file, embedding_model, lines, vectors))

    async def search(
        self, resume_id: str, vector: Sequence[float], k: int
    ) -> list[ResumeLineMatch]:
        self.calls.append(("search", resume_id, vector, k))
        return [MATCH]

    async def get_line(self, resume_id: str, n: int) -> ResumeLine | None:
        self.calls.append(("get_line", resume_id, n))
        return LINE


class Connector:
    """Counts connections; the first `failures` of them fail."""

    def __init__(self, failures: int = 0) -> None:
        self.store = FakeStore()
        self.attempts = 0
        self._failures = failures

    async def __call__(self) -> ResumeStore:
        self.attempts += 1
        await asyncio.sleep(0)  # let another caller in, as a real connection would
        if self.attempts <= self._failures:
            raise ResumeStoreError("Could not read the database address")
        return self.store


def test_nothing_connects_until_the_first_call_and_then_only_once() -> None:
    connect = Connector()
    store = LazyResumeStore(connect)
    assert connect.attempts == 0

    async def use() -> tuple[bool, list[ResumeLineMatch], ResumeLine | None]:
        found = await store.has("a", "m")
        await store.save("a", "r.docx", "m", [LINE], [[0.1]])
        return found, await store.search("a", [0.1], k=3), await store.get_line("a", 0)

    assert asyncio.run(use()) == (True, [MATCH], LINE)
    assert connect.attempts == 1
    assert connect.store.calls == [
        ("has", "a", "m"),
        ("save", "a", "r.docx", "m", [LINE], [[0.1]]),
        ("search", "a", [0.1], 3),
        ("get_line", "a", 0),
    ]


def test_two_calls_at_the_same_moment_share_one_connection() -> None:
    connect = Connector()
    store = LazyResumeStore(connect)

    async def use() -> None:
        await asyncio.gather(store.has("a", "m"), store.has("b", "m"))

    asyncio.run(use())

    assert connect.attempts == 1


def test_a_failed_connection_fails_that_call_and_the_next_call_tries_again() -> None:
    connect = Connector(failures=1)
    store = LazyResumeStore(connect)

    async def use() -> bool:
        with pytest.raises(ResumeStoreError, match="database address"):
            await store.has("a", "m")
        return await store.has("a", "m")

    assert asyncio.run(use()) is True
    assert connect.attempts == 2
