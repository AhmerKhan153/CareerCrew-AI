"""The one OpenAI-compatible client of the Worker: Ollama locally, Foundry in Azure.

This module and `safety.py` are the only ones that import a model SDK (AGENTS.md §3). The
Reader agent gets Agent Framework's chat client built on the same connection.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from agent_framework import SupportsChatGetResponse
from agent_framework.openai import OpenAIChatCompletionClient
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


def agent_chat_client(client: AsyncOpenAI, model: str) -> SupportsChatGetResponse:
    """What an Agent Framework agent talks to: chat completions for `model` over `client`."""
    return OpenAIChatCompletionClient(model=model, async_client=client)
