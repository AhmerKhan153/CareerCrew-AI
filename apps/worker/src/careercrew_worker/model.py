"""OpenAI-compatible adapter for the `ChatModel` port: Ollama locally, Foundry in Azure.

The only module that imports the `openai` SDK (AGENTS.md §3).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from openai import APIError, APIStatusError, AsyncOpenAI

from careercrew_ports import ChatModelError

# Reasoning models (qwen3) spend output tokens on thinking before they answer: measured at
# 380 to 1,630 tokens for a one-sentence summary. A lower cap sometimes leaves no answer.
MAX_OUTPUT_TOKENS = 4096

# Ollama ignores the key and the SDK insists on one. Azure auth is Phase 3 (managed identity).
_NO_API_KEY = "unused"


class OpenAIChatModel:
    """Makes one chat completion call. The client decides which server answers."""

    def __init__(self, client: AsyncOpenAI, model: str) -> None:
        self._client = client
        self._model = model

    @property
    def name(self) -> str:
        return self._model

    @property
    def base_url(self) -> str:
        return str(self._client.base_url)

    async def complete(self, *, system: str, user: str) -> str:
        try:
            completion = await self._client.chat.completions.create(
                model=self._model,
                max_tokens=MAX_OUTPUT_TOKENS,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
        except APIStatusError as exc:
            raise ChatModelError(f"The model refused the call: HTTP {exc.status_code}") from exc
        except APIError as exc:
            raise ChatModelError(f"Could not reach the model: {type(exc).__name__}") from exc
        text = completion.choices[0].message.content if completion.choices else None
        if text is None or not text.strip():
            raise ChatModelError("The model returned no text")
        return text.strip()


@asynccontextmanager
async def open_chat_model(
    *,
    base_url: str,
    model: str,
    timeout_seconds: float,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncIterator[OpenAIChatModel]:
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
        yield OpenAIChatModel(client, model)
