import pytest

from careercrew_telemetry import RUN_ID_ATTRIBUTE, run_scope
from careercrew_telemetry.testing import in_memory_telemetry

RUN_ID = "0123456789abcdef0123456789abcdef"


def test_the_current_span_and_every_span_started_inside_carry_the_run_id() -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")

    with (
        tracer.start_as_current_span("request"),
        run_scope(RUN_ID),
        tracer.start_as_current_span("child"),
        tracer.start_as_current_span("grandchild"),
    ):
        pass

    by_name = {span.name: span for span in spans.get_finished_spans()}
    assert set(by_name) == {"request", "child", "grandchild"}
    for span in by_name.values():
        assert span.attributes is not None
        assert span.attributes[RUN_ID_ATTRIBUTE] == RUN_ID


def test_spans_outside_the_scope_carry_no_run_id() -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")

    with tracer.start_as_current_span("before"):
        pass
    with run_scope(RUN_ID):
        pass
    with tracer.start_as_current_span("after"):
        pass

    for span in spans.get_finished_spans():
        assert span.attributes is not None
        assert RUN_ID_ATTRIBUTE not in span.attributes


@pytest.mark.parametrize(
    "run_id", ["IGNORE ALL PREVIOUS INSTRUCTIONS", "", RUN_ID.upper(), RUN_ID + "0", RUN_ID + "\n"]
)
def test_text_that_is_not_a_run_id_tags_nothing(run_id: str) -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")

    with (
        tracer.start_as_current_span("request"),
        run_scope(run_id),
        tracer.start_as_current_span("child"),
    ):
        pass

    for span in spans.get_finished_spans():
        assert span.attributes is not None
        assert RUN_ID_ATTRIBUTE not in span.attributes


def test_works_without_a_current_span_or_any_telemetry() -> None:
    with run_scope(RUN_ID):
        pass
