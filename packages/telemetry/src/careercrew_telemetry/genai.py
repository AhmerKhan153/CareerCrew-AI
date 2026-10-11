"""A span for one model call, named and tagged the way OpenTelemetry describes GenAI calls.

Only names and counts are recorded: prompts, replies and error messages may quote untrusted
input, so they never reach a span.
"""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager

from opentelemetry.trace import Span, SpanKind, StatusCode, Tracer


def chat_span(
    tracer: Tracer, *, model: str, provider: str, server_address: str | None, max_tokens: int
) -> AbstractContextManager[Span]:
    """Time one chat completion call. An exception marks the span failed and is re-raised."""
    attributes: dict[str, str | int] = {"gen_ai.request.max_tokens": max_tokens}
    return _model_call_span(tracer, "chat", model, provider, server_address, attributes)


def embeddings_span(
    tracer: Tracer, *, model: str, provider: str, server_address: str | None
) -> AbstractContextManager[Span]:
    """Time one call that turns texts into vectors. Fails like `chat_span`."""
    return _model_call_span(tracer, "embeddings", model, provider, server_address, {})


@contextmanager
def _model_call_span(
    tracer: Tracer,
    operation: str,
    model: str,
    provider: str,
    server_address: str | None,
    extra: dict[str, str | int],
) -> Iterator[Span]:
    attributes: dict[str, str | int] = {
        "gen_ai.operation.name": operation,
        "gen_ai.provider.name": provider,
        "gen_ai.request.model": model,
        **extra,
    }
    if server_address:
        attributes["server.address"] = server_address
    with tracer.start_as_current_span(
        f"{operation} {model}",
        kind=SpanKind.CLIENT,
        attributes=attributes,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except BaseException as exc:  # also a cancelled call, e.g. at shutdown
            # Adapters wrap the SDK's error in their own; the wrapped one says what went wrong.
            span.set_attribute("error.type", type(exc.__cause__ or exc).__name__)
            span.set_status(StatusCode.ERROR)
            raise


def record_token_usage(span: Span, *, input_tokens: int | None, output_tokens: int | None) -> None:
    """Record what the call cost in tokens, where the server reported it."""
    if input_tokens is not None:
        span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
    if output_tokens is not None:
        span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
