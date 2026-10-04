"""Put the run ID on every span of a run, so one search in the dashboard finds the whole run."""

from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import context, trace
from opentelemetry.sdk.trace import Span, SpanProcessor

RUN_ID_ATTRIBUTE = "run_id"

_RUN_ID_KEY = context.create_key("careercrew.run_id")


@contextmanager
def run_scope(run_id: str) -> Iterator[None]:
    """Tag the current span, and every span started inside the block, with `run_id`.

    The ID stays in this process: it is not sent to other services as baggage.
    """
    trace.get_current_span().set_attribute(RUN_ID_ATTRIBUTE, run_id)
    token = context.attach(context.set_value(_RUN_ID_KEY, run_id))
    try:
        yield
    finally:
        context.detach(token)


class RunIdSpanProcessor(SpanProcessor):
    """Copies the run ID of the surrounding `run_scope` onto each new span."""

    def on_start(self, span: Span, parent_context: context.Context | None = None) -> None:
        run_id = context.get_value(_RUN_ID_KEY, parent_context)
        if isinstance(run_id, str):
            span.set_attribute(RUN_ID_ATTRIBUTE, run_id)
