import httpx
import pytest
from fastapi.testclient import TestClient

from careercrew_api.main import create_app
from careercrew_api.publisher import DaprJobPublisher
from careercrew_dapr import DaprRunStateStore
from careercrew_telemetry import RUN_ID_ATTRIBUTE
from careercrew_telemetry.testing import in_memory_telemetry

POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."
VALID_BODY = {"resume_file": "resumes/me.pdf", "job_posting": POSTING}
TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
TRACEPARENT = f"00-{TRACE_ID}-b7ad6b7169203331-01"


def _trace_id(traceparent: str) -> str:
    return traceparent.split("-")[1]


def test_a_run_is_one_trace_from_the_request_to_the_dapr_calls() -> None:
    telemetry, spans = in_memory_telemetry()
    sent: list[httpx.Request] = []

    def sidecar(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(204)

    dapr = httpx.AsyncClient(transport=httpx.MockTransport(sidecar), base_url="http://dapr.test")
    telemetry.instrument_client(dapr)
    app = create_app(
        publisher=DaprJobPublisher(dapr, "jobs", "runs", "decisions"),
        run_states=DaprRunStateStore(dapr, "statestore"),
        telemetry=telemetry,
    )

    response = TestClient(app).post("/runs", json=VALID_BODY, headers={"traceparent": TRACEPARENT})

    run_id = response.json()["run_id"]
    assert [request.url.path for request in sent] == [
        "/v1.0/state/statestore",
        "/v1.0/publish/jobs/runs",
    ]
    for request in sent:
        assert _trace_id(request.headers["traceparent"]) == TRACE_ID
        assert "baggage" not in request.headers
    finished = spans.get_finished_spans()
    assert [span.name for span in finished] == ["POST", "POST", "POST /runs"]
    for span in finished:
        assert format(span.context.trace_id, "032x") == TRACE_ID
        assert span.attributes is not None
        assert span.attributes[RUN_ID_ATTRIBUTE] == run_id


def test_reading_a_run_tags_the_span_with_its_id() -> None:
    telemetry, spans = in_memory_telemetry()
    dapr = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(204)), base_url="http://dapr.test"
    )
    telemetry.instrument_client(dapr)
    app = create_app(
        publisher=DaprJobPublisher(dapr, "jobs", "runs", "decisions"),
        run_states=DaprRunStateStore(dapr, "statestore"),
        telemetry=telemetry,
    )
    run_id = "0123456789abcdef0123456789abcdef"

    assert TestClient(app).get(f"/runs/{run_id}").status_code == 404

    finished = spans.get_finished_spans()
    assert [span.name for span in finished] == ["GET", "GET /runs/{run_id}"]
    for span in finished:
        assert span.attributes is not None
        assert span.attributes[RUN_ID_ATTRIBUTE] == run_id


def test_spans_never_hold_the_job_posting() -> None:
    telemetry, spans = in_memory_telemetry()
    dapr = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(204)), base_url="http://dapr.test"
    )
    telemetry.instrument_client(dapr)
    app = create_app(
        publisher=DaprJobPublisher(dapr, "jobs", "runs", "decisions"),
        run_states=DaprRunStateStore(dapr, "statestore"),
        telemetry=telemetry,
    )

    TestClient(app).post("/runs", json=VALID_BODY)

    for span in spans.get_finished_spans():
        assert POSTING not in span.to_json()


def test_default_app_traces_when_the_environment_names_an_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")
    telemetry = create_app().state.telemetry
    assert telemetry.enabled
    telemetry.shutdown()

    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    assert not create_app().state.telemetry.enabled


def test_an_app_built_with_fakes_does_not_trace_unless_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")
    dapr = httpx.AsyncClient(base_url="http://dapr.test")
    app = create_app(
        publisher=DaprJobPublisher(dapr, "jobs", "runs", "decisions"),
        run_states=DaprRunStateStore(dapr, "statestore"),
    )

    assert not app.state.telemetry.enabled


def test_the_default_app_traces_its_own_calls_to_dapr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DAPR_HTTP_PORT", "1")  # nothing listens there: the call fails fast
    telemetry, spans = in_memory_telemetry()
    app = create_app(telemetry=telemetry)

    with TestClient(app) as client:
        response = client.post("/runs", json=VALID_BODY)

    assert response.status_code == 503
    by_kind = {span.kind.name: span for span in spans.get_finished_spans()}
    assert set(by_kind) == {"CLIENT", "SERVER"}
    assert by_kind["CLIENT"].parent is not None
    assert by_kind["CLIENT"].parent.span_id == by_kind["SERVER"].context.span_id
    assert by_kind["CLIENT"].attributes is not None
    assert RUN_ID_ATTRIBUTE in by_kind["CLIENT"].attributes
