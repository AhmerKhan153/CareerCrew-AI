"""OpenAI-compatible adapter for the `ChatModel` port: Ollama locally, Foundry in Azure."""

from openai import APIError, APIStatusError, AsyncOpenAI

from careercrew_ports import ChatModelError

# Reasoning models (qwen3) spend output tokens on thinking before they answer: measured at
# 380 to 1,630 tokens for a one-sentence summary. A lower cap sometimes leaves no answer.
MAX_OUTPUT_TOKENS = 4096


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
