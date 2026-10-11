"""The two tools called the way a client calls them: through the MCP protocol, in process."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

import pytest
from mcp import Client
from mcp.types import CallToolResult

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_mcp.lookup import ResumeLookup
from careercrew_mcp.server import build_server
from careercrew_ports import EmbeddingError, ResumeStoreError
from careercrew_telemetry.testing import in_memory_telemetry

RESUME_ID = "30c647a6d62910997b65284436d83cb88b79f873c747db9bf06e0958ebe02487"
LINE = ResumeLine(n=2, section="Experience", text="Managed PostgreSQL schema migrations")
MATCH = ResumeLineMatch(line=LINE, score=0.71)


class FakeEmbedder:
    model = "nomic-embed-text"

    def __init__(self) -> None:
        self.texts: list[list[str]] = []
        self.error: Exception | None = None

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self.error is not None:
            raise self.error
        self.texts.append(list(texts))
        return [[0.1, 0.2] for _ in texts]


class FakeStore:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.error: Exception | None = None

    async def has(self, resume_id: str, embedding_model: str) -> bool:
        raise AssertionError("the tools never ask this")

    async def save(self, *args: Any) -> None:
        raise AssertionError("the tools never write")

    async def search(
        self, resume_id: str, vector: Sequence[float], k: int
    ) -> list[ResumeLineMatch]:
        if self.error is not None:
            raise self.error
        self.calls.append(("search", resume_id, list(vector), k))
        return [MATCH] if resume_id == RESUME_ID else []

    async def get_line(self, resume_id: str, n: int) -> ResumeLine | None:
        if self.error is not None:
            raise self.error
        self.calls.append(("get_line", resume_id, n))
        return LINE if (resume_id, n) == (RESUME_ID, LINE.n) else None


class Tools:
    """A server over fakes, and a way to call it as an MCP client."""

    def __init__(self, lookup: ResumeLookup | None = None) -> None:
        self.embedder = FakeEmbedder()
        self.store = FakeStore()
        self._lookup = lookup or ResumeLookup(self.embedder, self.store)

    @asynccontextmanager
    async def _open(self) -> AsyncIterator[ResumeLookup]:
        yield self._lookup

    def call(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        async def run() -> CallToolResult:
            async with Client(build_server(self._open)) as client:
                return await client.call_tool(name, arguments)

        return asyncio.run(run())


def _text(result: CallToolResult) -> str:
    return " ".join(getattr(block, "text", "") for block in result.content)


def test_the_server_offers_two_read_only_tools_with_limits_on_their_arguments() -> None:
    tools = Tools()

    async def listed() -> dict[str, Any]:
        async with Client(build_server(tools._open)) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    found = asyncio.run(listed())

    assert set(found) == {"search_resume", "get_resume_line"}
    for tool in found.values():
        assert tool.annotations.read_only_hint is True
        assert tool.description
    search = found["search_resume"].input_schema["properties"]
    assert set(search) == {"resume_id", "query", "k"}
    assert search["resume_id"]["pattern"] == "^[0-9a-f]{64}$"
    assert (search["query"]["maxLength"], search["k"]["maximum"]) == (500, 10)


def test_search_resume_embeds_the_query_and_returns_the_closest_lines() -> None:
    tools = Tools()

    result = tools.call(
        "search_resume", {"resume_id": RESUME_ID, "query": "PostgreSQL migrations", "k": 5}
    )

    assert not result.is_error
    assert result.structured_content == {"result": [MATCH.model_dump()]}
    assert tools.embedder.texts == [["PostgreSQL migrations"]]
    assert tools.store.calls == [("search", RESUME_ID, [0.1, 0.2], 5)]


def test_search_resume_returns_three_lines_unless_asked_and_none_for_an_unknown_resume() -> None:
    tools = Tools()
    other = "0" * 64

    result = tools.call("search_resume", {"resume_id": other, "query": "Python"})

    assert result.structured_content == {"result": []}
    assert tools.store.calls == [("search", other, [0.1, 0.2], 3)]


def test_get_resume_line_returns_the_line_or_null() -> None:
    tools = Tools()

    found = tools.call("get_resume_line", {"resume_id": RESUME_ID, "n": 2})
    missing = tools.call("get_resume_line", {"resume_id": RESUME_ID, "n": 99})

    assert found.structured_content == {"result": LINE.model_dump()}
    assert (missing.is_error, missing.structured_content) == (False, {"result": None})
    assert tools.embedder.texts == []


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("search_resume", {"resume_id": "../etc/passwd", "query": "Python"}),
        ("search_resume", {"resume_id": RESUME_ID.upper(), "query": "Python"}),
        ("search_resume", {"resume_id": RESUME_ID, "query": "x"}),
        ("search_resume", {"resume_id": RESUME_ID, "query": "x" * 501}),
        ("search_resume", {"resume_id": RESUME_ID, "query": "Python", "k": 0}),
        ("search_resume", {"resume_id": RESUME_ID, "query": "Python", "k": 11}),
        ("search_resume", {"resume_id": RESUME_ID}),
        ("get_resume_line", {"resume_id": RESUME_ID, "n": -1}),
        ("get_resume_line", {"resume_id": {"$ne": ""}, "n": 0}),
    ],
)
def test_arguments_outside_the_limits_are_refused_before_anything_is_looked_up(
    name: str, arguments: dict[str, Any]
) -> None:
    tools = Tools()

    result = tools.call(name, arguments)

    assert result.is_error
    assert tools.embedder.texts == []
    assert tools.store.calls == []


@pytest.mark.parametrize(
    ("failing", "error", "message"),
    [
        ("store", ResumeStoreError("Could not search resume 30c6: Timeout"), "Timeout"),
        ("embedder", EmbeddingError("Could not reach the embedding model: X"), "embedding model"),
    ],
)
def test_an_outage_is_a_tool_error_with_the_adapters_own_message(
    failing: str, error: Exception, message: str
) -> None:
    tools = Tools()
    setattr(getattr(tools, failing), "error", error)  # noqa: B010

    result = tools.call("search_resume", {"resume_id": RESUME_ID, "query": "Python"})

    assert result.is_error
    assert message in _text(result)


def test_an_unexpected_error_tells_the_caller_nothing_about_it() -> None:
    tools = Tools()
    tools.store.error = RuntimeError("mongodb://user:hunter2@host exploded")

    result = tools.call("get_resume_line", {"resume_id": RESUME_ID, "n": 2})

    assert result.is_error
    assert _text(result) == "Error executing tool get_resume_line"


def test_a_tool_call_is_a_span_that_names_the_tool_and_not_its_arguments() -> None:
    telemetry, exporter = in_memory_telemetry()
    embedder, store = FakeEmbedder(), FakeStore()
    tools = Tools(ResumeLookup(embedder, store, telemetry.tracer("test")))

    tools.call("search_resume", {"resume_id": RESUME_ID, "query": "PostgreSQL migrations"})

    [span] = exporter.get_finished_spans()
    assert span.name == "execute_tool search_resume"
    assert dict(span.attributes or {}) == {
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": "search_resume",
    }
