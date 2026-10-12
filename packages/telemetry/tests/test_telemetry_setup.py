import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from careercrew_telemetry import Telemetry, setup_telemetry
from careercrew_telemetry.testing import in_memory_telemetry

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
TRACEPARENT = f"00-{TRACE_ID}-b7ad6b7169203331-01"


def _app(telemetry: Telemetry) -> FastAPI:
    app = FastAPI(telemetry=telemetry.fastapi_config())

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/hello")
    async def hello() -> dict[str, str]:
        return {"hello": "world"}

    return app


def test_is_off_when_no_endpoint_is_configured() -> None:
    telemetry = setup_telemetry("svc", env={})

    assert not telemetry.enabled
    with telemetry.tracer("test").start_as_current_span("work") as span:
        assert not span.is_recording()


def test_is_on_when_an_endpoint_is_configured() -> None:
    telemetry = setup_telemetry("svc", env={"OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4317"})
    try:
        assert telemetry.enabled
    finally:
        telemetry.shutdown()


def test_a_disabled_telemetry_traces_nothing_and_shuts_down_quietly() -> None:
    telemetry = Telemetry.disabled()

    client = TestClient(_app(telemetry))

    assert client.get("/hello").status_code == 200
    telemetry.shutdown()


def test_spans_name_the_service_and_its_namespace() -> None:
    telemetry, spans = in_memory_telemetry("careercrew-api", env={"OTEL_SERVICE_NAMESPACE": "lab"})

    with telemetry.tracer("test").start_as_current_span("work"):
        pass

    resource = spans.get_finished_spans()[0].resource.attributes
    assert resource["service.name"] == "careercrew-api"
    assert resource["service.namespace"] == "lab"


def test_a_request_becomes_one_server_span_that_continues_the_callers_trace() -> None:
    telemetry, spans = in_memory_telemetry()
    client = TestClient(_app(telemetry))

    client.get("/hello", headers={"traceparent": TRACEPARENT})

    (span,) = spans.get_finished_spans()
    assert span.name == "GET /hello"
    assert format(span.context.trace_id, "032x") == TRACE_ID


def test_health_checks_are_not_traced() -> None:
    telemetry, spans = in_memory_telemetry()
    client = TestClient(_app(telemetry))

    client.get("/health")

    assert spans.get_finished_spans() == ()


def test_only_the_stream_of_a_runs_events_is_left_out_not_every_path_that_ends_like_it() -> None:
    telemetry, spans = in_memory_telemetry()
    app = FastAPI(telemetry=telemetry.fastapi_config())
    run_id = "0123456789abcdef0123456789abcdef"

    @app.get("/runs/{run}/events")
    @app.get("/topics/{topic}/events")
    async def anything() -> dict[str, str]:
        return {}

    client = TestClient(app)
    client.get(f"/runs/{run_id}/events")
    assert spans.get_finished_spans() == ()

    client.get("/topics/orders/events")
    client.get("/runs/not-a-run-id/events")
    assert len(spans.get_finished_spans()) == 2


def test_an_instrumented_client_sends_the_trace_context_with_each_request() -> None:
    telemetry, spans = in_memory_telemetry()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        telemetry.instrument_client(client)
        with telemetry.tracer("test").start_as_current_span("work") as parent:
            client.post("http://sidecar.test/v1.0/publish/jobs/runs")

    trace_id = format(parent.get_span_context().trace_id, "032x")
    assert seen[0].headers["traceparent"].split("-")[1] == trace_id
    assert [span.name for span in spans.get_finished_spans()] == ["POST", "work"]
