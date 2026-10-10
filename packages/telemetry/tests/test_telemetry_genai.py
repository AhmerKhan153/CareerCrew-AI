import asyncio

import pytest

from careercrew_telemetry import chat_span, embeddings_span, record_token_usage
from careercrew_telemetry.testing import in_memory_telemetry

SECRET = "text copied from the job posting"  # noqa: S105


def test_a_chat_span_describes_the_model_call() -> None:
    telemetry, spans = in_memory_telemetry()

    with chat_span(
        telemetry.tracer("test"),
        model="qwen3:4b",
        provider="ollama",
        server_address="localhost",
        max_tokens=4096,
    ) as span:
        record_token_usage(span, input_tokens=42, output_tokens=7)

    (finished,) = spans.get_finished_spans()
    assert finished.name == "chat qwen3:4b"
    assert finished.kind.name == "CLIENT"
    assert finished.status.is_ok or finished.status.status_code.name == "UNSET"
    assert finished.attributes == {
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": "ollama",
        "gen_ai.request.model": "qwen3:4b",
        "gen_ai.request.max_tokens": 4096,
        "server.address": "localhost",
        "gen_ai.usage.input_tokens": 42,
        "gen_ai.usage.output_tokens": 7,
    }


def test_unknown_token_counts_are_left_out() -> None:
    telemetry, spans = in_memory_telemetry()

    with chat_span(
        telemetry.tracer("test"), model="m", provider="p", server_address=None, max_tokens=1
    ) as span:
        record_token_usage(span, input_tokens=None, output_tokens=None)

    (finished,) = spans.get_finished_spans()
    assert finished.attributes is not None
    assert not any(key.startswith("gen_ai.usage") for key in finished.attributes)
    assert "server.address" not in finished.attributes


def test_a_failure_marks_the_span_with_the_error_type_but_never_its_message() -> None:
    telemetry, spans = in_memory_telemetry()

    with (
        pytest.raises(RuntimeError),
        chat_span(
            telemetry.tracer("test"), model="m", provider="p", server_address=None, max_tokens=1
        ),
    ):
        try:
            raise TimeoutError(SECRET)
        except TimeoutError as exc:
            raise RuntimeError(SECRET) from exc

    (finished,) = spans.get_finished_spans()
    assert finished.status.status_code.name == "ERROR"
    assert finished.status.description is None
    assert finished.attributes is not None
    assert finished.attributes["error.type"] == "TimeoutError"
    assert finished.events == ()
    assert SECRET not in repr(finished.to_json())


def test_a_cancelled_call_is_marked_as_an_error_too() -> None:
    telemetry, spans = in_memory_telemetry()

    with (
        pytest.raises(asyncio.CancelledError),
        chat_span(
            telemetry.tracer("test"), model="m", provider="p", server_address=None, max_tokens=1
        ),
    ):
        raise asyncio.CancelledError

    (finished,) = spans.get_finished_spans()
    assert finished.status.status_code.name == "ERROR"
    assert finished.attributes is not None
    assert finished.attributes["error.type"] == "CancelledError"


def test_an_embeddings_span_describes_the_call_without_a_token_cap() -> None:
    telemetry, spans = in_memory_telemetry()

    with embeddings_span(
        telemetry.tracer("test"),
        model="nomic-embed-text",
        provider="ollama",
        server_address="localhost",
    ) as span:
        record_token_usage(span, input_tokens=12, output_tokens=None)

    (finished,) = spans.get_finished_spans()
    assert finished.name == "embeddings nomic-embed-text"
    assert finished.kind.name == "CLIENT"
    assert finished.attributes == {
        "gen_ai.operation.name": "embeddings",
        "gen_ai.provider.name": "ollama",
        "gen_ai.request.model": "nomic-embed-text",
        "server.address": "localhost",
        "gen_ai.usage.input_tokens": 12,
    }


def test_a_failed_embeddings_call_is_marked_like_a_failed_chat() -> None:
    telemetry, spans = in_memory_telemetry()

    with (
        pytest.raises(RuntimeError),
        embeddings_span(telemetry.tracer("test"), model="m", provider="p", server_address=None),
    ):
        raise RuntimeError(SECRET)

    (finished,) = spans.get_finished_spans()
    assert finished.status.status_code.name == "ERROR"
    assert finished.attributes is not None
    assert finished.attributes["error.type"] == "RuntimeError"
    assert SECRET not in repr(finished.to_json())
