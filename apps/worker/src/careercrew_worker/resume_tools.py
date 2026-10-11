"""MCP adapter for the `ResumeTools` port: calls the resume tools on the MCP server.

Each call opens its own short connection, so the Worker starts and runs its other steps
whether or not the MCP server is up, and a restarted server needs nothing from the Worker.
The SDK sends the current trace context with every call.
"""

import logging
from typing import Any

from mcp import Client, MCPError
from mcp.server import MCPServer
from mcp.types import CallToolResult
from pydantic import TypeAdapter, ValidationError

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_ports import ResumeToolsError

logger = logging.getLogger(__name__)

_MATCHES = TypeAdapter(list[ResumeLineMatch])
_LINE: TypeAdapter[ResumeLine | None] = TypeAdapter(ResumeLine | None)

# The SDK wraps a tool's return value in an object with this one field.
_RESULT = "result"


class McpResumeTools:
    """Calls `search_resume` and `get_resume_line` at `server`: the server's URL.

    Tests pass the server itself and are connected to it in process.
    """

    def __init__(self, server: str | MCPServer[Any], *, timeout_seconds: float = 60.0) -> None:
        self._server = server
        self._timeout_seconds = timeout_seconds

    async def search_resume(self, resume_id: str, query: str, k: int) -> list[ResumeLineMatch]:
        arguments = {"resume_id": resume_id, "query": query, "k": k}
        return await self._call("search_resume", arguments, _MATCHES)

    async def get_resume_line(self, resume_id: str, n: int) -> ResumeLine | None:
        return await self._call("get_resume_line", {"resume_id": resume_id, "n": n}, _LINE)

    async def _call[T](self, tool: str, arguments: dict[str, Any], shape: TypeAdapter[T]) -> T:
        try:
            async with Client(self._server, read_timeout_seconds=self._timeout_seconds) as client:
                result = await client.call_tool(tool, arguments)
        except (ExceptionGroup, MCPError, OSError, TimeoutError) as exc:
            # The SDK runs the connection in a task group, which wraps what went wrong.
            cause = _describe(_innermost(exc))
            logger.warning("The resume tool %s could not be called: %s", tool, cause)
            raise ResumeToolsError(f"Could not reach the resume tools: {cause}") from None
        if result.is_error:
            raise ResumeToolsError(f"The resume tool {tool} failed: {_reason(result)}")
        try:
            return shape.validate_python((result.structured_content or {})[_RESULT])
        except (KeyError, ValidationError):
            # `from None`: the message would quote a resume line.
            raise ResumeToolsError(
                f"The resume tool {tool} answered in an unexpected shape"
            ) from None


def _innermost(error: BaseException) -> BaseException:
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return error


def _describe(error: BaseException) -> str:
    """The error's type, and for a protocol error its code; never its text, which the server
    or the network wrote."""
    if isinstance(error, MCPError):
        return f"{type(error).__name__} {error.error.code}"
    return type(error).__name__


def _reason(result: CallToolResult) -> str:
    """The first line of the tool's own error text. Later lines can quote the arguments."""
    for block in result.content:
        text = getattr(block, "text", None)
        if isinstance(text, str) and text.strip():
            return text.strip().splitlines()[0][:200]
    return "no reason given"
