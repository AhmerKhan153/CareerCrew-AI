"""Put the run ID on every span of a run, so one search in the dashboard finds the whole run."""

import re
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import context, trace
from opentelemetry.sdk.trace import Span, SpanProcessor

RUN_ID_ATTRIBUTE = "run_id"
# Whether the safety check flagged the run's input: a yes or no, never the input itself.
SAFETY_FLAGGED_ATTRIBUTE = "careercrew.safety.flagged"
# Whether the Interview Coach answered a run: a yes or no.
COACH_ANSWERED_ATTRIBUTE = "careercrew.coach.answered"

_RUN_ID_KEY = context.create_key("careercrew.run_id")
# The API mints run IDs as 32 lower-case hex characters. A message from elsewhere could carry
# any text as its ID, and that must not become a span attribute.
_RUN_ID = re.compile(r"[0-9a-f]{32}")


@contextmanager
def run_scope(run_id: str) -> Iterator[None]:
    """Tag the current span, and every span started inside the block, with `run_id`.

    The ID stays in this process: it is not sent to other services as baggage. An ID that is
    not a well-formed run ID tags nothing.
    """
    if not _RUN_ID.fullmatch(run_id):
        yield
        return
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


def current_trace_id() -> str | None:
    """The ID of the trace the caller is in, as 32 hex characters; None outside any span."""
    span_context = trace.get_current_span().get_span_context()
    return format(span_context.trace_id, "032x") if span_context.is_valid else None
