"""OpenAI-compatible adapter for the `Embedder` port: `nomic-embed-text` on Ollama locally.

It uses the service's one model client (`client.py`), so the address, timeout and retries
are the same as for the chat models.
"""

from collections.abc import Sequence

from openai import APIError, APIStatusError, AsyncOpenAI

from careercrew_ports import EmbeddingError
from careercrew_telemetry import Telemetry, Tracer, embeddings_span, record_token_usage


class OpenAIEmbedder:
    """Turns texts into vectors with one `POST /embeddings` call per batch."""

    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        provider: str,
        tracer: Tracer | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._provider = provider
        self._tracer = tracer or Telemetry.disabled().tracer(__name__)

    @property
    def model(self) -> str:
        return self._model

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        with embeddings_span(
            self._tracer,
            model=self._model,
            provider=self._provider,
            server_address=self._client.base_url.host,
        ) as span:
            try:
                response = await self._client.embeddings.create(
                    model=self._model, input=list(texts), encoding_format="float"
                )
            except APIStatusError as exc:
                raise EmbeddingError(
                    f"The embedding model refused the call: HTTP {exc.status_code}"
                ) from exc
            except APIError as exc:
                raise EmbeddingError(
                    f"Could not reach the embedding model: {type(exc).__name__}"
                ) from exc
            usage = response.usage
            record_token_usage(
                span, input_tokens=usage.prompt_tokens if usage else None, output_tokens=None
            )
        # The API may answer out of order; each vector says which text it belongs to.
        vectors = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
        if len(vectors) != len(texts):
            raise EmbeddingError(f"Asked for {len(texts)} vectors and got {len(vectors)}")
        return vectors
