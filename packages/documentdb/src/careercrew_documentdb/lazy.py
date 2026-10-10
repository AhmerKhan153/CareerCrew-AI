"""A `ResumeStore` that connects on first use.

The database address is a secret a service reads from its Dapr sidecar. At start-up the
sidecar may not be ready yet, so the connection is made when the first call needs it; a call
that cannot get it fails with the reason, and the next call tries again.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_ports import ResumeStore

Connect = Callable[[], Awaitable[ResumeStore]]


class LazyResumeStore:
    """Passes every call on to the store that `connect` returns, calling it once."""

    def __init__(self, connect: Connect) -> None:
        self._connect = connect
        self._store: ResumeStore | None = None
        self._lock = asyncio.Lock()

    async def _connected(self) -> ResumeStore:
        # The lock keeps two runs that start together from connecting twice.
        async with self._lock:
            if self._store is None:
                self._store = await self._connect()
            return self._store

    async def has(self, resume_id: str, embedding_model: str) -> bool:
        return await (await self._connected()).has(resume_id, embedding_model)

    async def save(
        self,
        resume_id: str,
        resume_file: str,
        embedding_model: str,
        lines: Sequence[ResumeLine],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        store = await self._connected()
        await store.save(resume_id, resume_file, embedding_model, lines, vectors)

    async def search(
        self, resume_id: str, vector: Sequence[float], k: int
    ) -> list[ResumeLineMatch]:
        return await (await self._connected()).search(resume_id, vector, k)

    async def get_line(self, resume_id: str, n: int) -> ResumeLine | None:
        return await (await self._connected()).get_line(resume_id, n)
