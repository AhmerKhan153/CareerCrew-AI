"""The Worker's MCP client against a small MCP server with the two tools, in process.

The real server is `apps/mcp`; `evals/test_match.py` runs this client against it.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

import pytest
from mcp import MCPError
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_ports import ResumeToolsError
from careercrew_worker.resume_tools import McpResumeTools

RESUME_ID = "30c647a6d62910997b65284436d83cb88b79f873c747db9bf06e0958ebe02487"
LINE = ResumeLine(n=2, section="Experience", text="Managed PostgreSQL schema migrations")
MATCH = ResumeLineMatch(line=LINE, score=0.71)
QUERY = "PostgreSQL migrations at a bank"


class Stub:
    """An MCP server shaped like the real one; `error` makes its search fail."""

    def __init__(self) -> None:
        self.searches: list[tuple[str, str, int]] = []
        self.error: Exception | None = None
        self.server = MCPServer("stub")

        @self.server.tool()
        async def search_resume(
            resume_id: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")], query: str, k: int = 3
        ) -> list[ResumeLineMatch]:
            """Find lines."""
            if self.error is not None:
                raise self.error
            self.searches.append((resume_id, query, k))
            return [MATCH]

        @self.server.tool()
        async def get_resume_line(resume_id: str, n: int) -> ResumeLine | None:
            """Read a line."""
            return LINE if n == LINE.n else None


def _use[T](server: MCPServer[Any] | str, work: Callable[[McpResumeTools], Awaitable[T]]) -> T:
    return asyncio.run(work(McpResumeTools(server, timeout_seconds=5.0)))


def _search(server: MCPServer[Any] | str, resume_id: str = RESUME_ID) -> list[ResumeLineMatch]:
    return _use(server, lambda tools: tools.search_resume(resume_id, QUERY, 3))


def test_search_resume_sends_its_arguments_and_returns_the_matches_as_contracts() -> None:
    stub = Stub()

    assert _search(stub.server) == [MATCH]
    assert stub.searches == [(RESUME_ID, QUERY, 3)]


def test_get_resume_line_returns_the_line_or_none() -> None:
    assert _use(Stub().server, lambda tools: tools.get_resume_line(RESUME_ID, 2)) == LINE
    assert _use(Stub().server, lambda tools: tools.get_resume_line(RESUME_ID, 9)) is None


def test_a_server_that_is_not_running_is_a_tools_error_that_names_the_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with (
        caplog.at_level(logging.WARNING, logger="careercrew_worker.resume_tools"),
        pytest.raises(ResumeToolsError) as raised,
    ):
        _search("http://127.0.0.1:9/mcp")

    assert str(raised.value) == "Could not reach the resume tools: ConnectError"
    assert raised.value.__cause__ is None
    assert caplog.messages == ["The resume tool search_resume could not be called: ConnectError"]


def test_a_protocol_error_is_a_tools_error_with_its_code_and_not_its_text() -> None:
    stub = Stub()
    stub.error = MCPError(-32000, f"cannot serve {QUERY}")

    with pytest.raises(ResumeToolsError) as raised:
        _search(stub.server)

    assert str(raised.value) == "Could not reach the resume tools: MCPError -32000"


def test_a_tool_that_reports_a_failure_is_a_tools_error_with_its_first_line_only() -> None:
    stub = Stub()
    stub.error = ToolError("Could not search resume 30c6: Timeout\nsecond line " + "x" * 400)

    with pytest.raises(ResumeToolsError) as raised:
        _search(stub.server)

    assert str(raised.value) == (
        "The resume tool search_resume failed: Error executing tool search_resume: "
        "Could not search resume 30c6: Timeout"
    )


def test_a_long_reason_is_cut() -> None:
    stub = Stub()
    stub.error = ToolError("y" * 1000)

    with pytest.raises(ResumeToolsError) as raised:
        _search(stub.server)

    assert len(str(raised.value)) == len("The resume tool search_resume failed: ") + 200


def test_refused_arguments_are_a_tools_error_that_does_not_quote_them() -> None:
    stub = Stub()

    with pytest.raises(ResumeToolsError) as raised:
        _search(stub.server, resume_id="not-an-id")

    assert str(raised.value) == (
        "The resume tool search_resume failed: Error executing tool search_resume: "
        "1 validation error for search_resumeArguments"
    )
    assert stub.searches == []


def test_an_answer_in_another_shape_is_a_tools_error_without_its_text() -> None:
    other = MCPServer("another-server")

    @other.tool()
    async def search_resume(resume_id: str, query: str, k: int) -> list[str]:
        """Not the tool the Worker expects."""
        return ["Managed PostgreSQL schema migrations"]

    with pytest.raises(ResumeToolsError, match="unexpected shape") as raised:
        _search(other)

    assert "PostgreSQL" not in str(raised.value)
    assert raised.value.__cause__ is None
