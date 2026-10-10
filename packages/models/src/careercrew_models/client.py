"""Opens the OpenAI-compatible client: Ollama locally, Foundry in Azure."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from openai import AsyncOpenAI

# Ollama ignores the key and the SDK insists on one. Azure auth is Phase 3 (managed identity).
_NO_API_KEY = "unused"


@asynccontextmanager
async def open_model_client(
    *,
    base_url: str,
    timeout_seconds: float,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncIterator[AsyncOpenAI]:
    """Open a client for `base_url` and close it on exit. Tests pass a fake `transport`."""
    async with (
        httpx2.AsyncClient(transport=transport, timeout=timeout_seconds) as http_client,
        AsyncOpenAI(
            base_url=base_url,
            api_key=_NO_API_KEY,
            timeout=timeout_seconds,
            max_retries=0,
            http_client=http_client,
        ) as client,
    ):
        yield client
