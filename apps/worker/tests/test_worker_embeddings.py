import asyncio
import json
from pathlib import Path

import httpx2
import pytest

from careercrew_ports import EmbeddingError
from careercrew_telemetry import Telemetry
from careercrew_telemetry.testing import in_memory_telemetry
from careercrew_worker.embeddings import OpenAIEmbedder
from careercrew_worker.model import open_model_client

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "embeddings.json").read_text(encoding="utf-8"))
TEXTS = ["Jane Doe", "Built REST APIs with FastAPI"]


def _embed(
    transport: httpx2.MockTransport,
    texts: list[str] = TEXTS,
    telemetry: Telemetry | None = None,
) -> list[list[float]]:
    async def run() -> list[list[float]]:
        async with open_model_client(
            base_url="http://model.test/v1", timeout_seconds=5.0, transport=transport
        ) as client:
            tracer = (telemetry or Telemetry.disabled()).tracer("test")
            embedder = OpenAIEmbedder(client, "nomic-embed-text", "ollama", tracer)
            return await embedder.embed(texts)

    return asyncio.run(run())


def _replying(body: object, status: int = 200) -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda _: httpx2.Response(status, json=body))


def test_a_recorded_reply_gives_one_vector_per_text_in_order() -> None:
    vectors = _embed(_replying(RECORDED))

    assert vectors == [item["embedding"] for item in RECORDED["data"]]


def test_all_texts_go_in_one_call_to_the_embeddings_endpoint() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=RECORDED)

    _embed(httpx2.MockTransport(handler))

    assert len(seen) == 1
    assert seen[0].url.path == "/v1/embeddings"
    sent = json.loads(seen[0].content)
    assert (sent["model"], sent["input"], sent["encoding_format"]) == (
        "nomic-embed-text",
        TEXTS,
        "float",
    )


def test_vectors_that_come_back_out_of_order_are_put_back_in_order() -> None:
    shuffled = {**RECORDED, "data": list(reversed(RECORDED["data"]))}

    assert _embed(_replying(shuffled)) == [item["embedding"] for item in RECORDED["data"]]


def test_no_texts_means_no_call() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("no call expected")

    assert _embed(httpx2.MockTransport(handler), texts=[]) == []


def test_a_reply_with_too_few_vectors_is_an_error() -> None:
    short = {**RECORDED, "data": RECORDED["data"][:1]}

    with pytest.raises(EmbeddingError, match="Asked for 2 vectors and got 1"):
        _embed(_replying(short))


def test_a_refused_call_is_an_embedding_error_with_the_status() -> None:
    with pytest.raises(EmbeddingError, match="HTTP 404"):
        _embed(_replying({"error": {"message": "model not found"}}, status=404))


def test_an_unreachable_model_is_an_embedding_error() -> None:
    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    with pytest.raises(EmbeddingError, match="APIConnectionError"):
        _embed(httpx2.MockTransport(unreachable))


def test_the_call_gets_an_embeddings_span_with_its_token_count() -> None:
    telemetry, spans = in_memory_telemetry()

    _embed(_replying(RECORDED), telemetry=telemetry)

    (span,) = spans.get_finished_spans()
    assert span.name == "embeddings nomic-embed-text"
    assert span.attributes is not None
    assert span.attributes["gen_ai.usage.input_tokens"] == RECORDED["usage"]["prompt_tokens"]
    assert span.attributes["server.address"] == "model.test"
