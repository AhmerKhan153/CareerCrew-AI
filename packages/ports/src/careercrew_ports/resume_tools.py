"""Port for the two resume tools: find lines by meaning, and read one line.

Adapters decide how the tools are reached: over MCP from the Worker. The limits are part of
the port, so the caller and the server agree on them.
"""

from typing import Protocol

from careercrew_contracts import ResumeLine, ResumeLineMatch

MAX_QUERY_CHARS = 500
MAX_MATCHES = 10


class ResumeToolsError(Exception):
    """A tool could not be called or refused the call. Adapters raise this, not their own errors."""


class ResumeTools(Protocol):
    async def search_resume(self, resume_id: str, query: str, k: int) -> list[ResumeLineMatch]:
        """Return the resume's `k` lines closest in meaning to `query`, closest first.

        `query` is at most `MAX_QUERY_CHARS` long and `k` at most `MAX_MATCHES`. A resume
        that is not stored has no lines. Raises `ResumeToolsError` when the call fails.
        """
        ...

    async def get_resume_line(self, resume_id: str, n: int) -> ResumeLine | None:
        """Return line `n` of the resume, or None when there is no such resume or line.

        Raises `ResumeToolsError` when the call fails.
        """
        ...
