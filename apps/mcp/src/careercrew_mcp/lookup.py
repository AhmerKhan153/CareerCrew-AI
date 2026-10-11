"""What the two resume tools do, as plain code over the ports. `server.py` publishes it.

No model reads anything here: the only model call turns the query into a vector.
"""

from contextlib import AbstractContextManager

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_ports import Embedder, ResumeStore
from careercrew_telemetry import Span, Telemetry, Tracer


class ResumeLookup:
    """Finds stored resume lines by meaning or by position."""

    def __init__(
        self, embedder: Embedder, store: ResumeStore, tracer: Tracer | None = None
    ) -> None:
        self._embedder = embedder
        self._store = store
        self._tracer = tracer or Telemetry.disabled().tracer(__name__)

    async def search(self, resume_id: str, query: str, k: int) -> list[ResumeLineMatch]:
        """The resume's `k` lines closest in meaning to `query`, closest first."""
        with self._span("search_resume"):
            [vector] = await self._embedder.embed([query])
            return await self._store.search(resume_id, vector, k)

    async def get_line(self, resume_id: str, n: int) -> ResumeLine | None:
        """Line `n` of the resume, or None when it is not stored."""
        with self._span("get_resume_line"):
            return await self._store.get_line(resume_id, n)

    def _span(self, tool: str) -> AbstractContextManager[Span]:
        # The name and attributes OpenTelemetry gives a tool call; never its arguments.
        return self._tracer.start_as_current_span(
            f"execute_tool {tool}",
            attributes={"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": tool},
        )
