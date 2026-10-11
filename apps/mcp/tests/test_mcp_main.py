"""The server as a web app: what a plain HTTP client sees."""

from collections.abc import Sequence
from typing import Any

import pytest
from starlette.testclient import TestClient

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_mcp.lookup import ResumeLookup
from careercrew_mcp.main import create_app
from careercrew_mcp.settings import load_settings
from careercrew_telemetry.testing import in_memory_telemetry

RESUME_ID = "30c647a6d62910997b65284436d83cb88b79f873c747db9bf06e0958ebe02487"
LINE = ResumeLine(n=2, section="Experience", text="Managed PostgreSQL schema migrations")
HEADERS = {"accept": "application/json, text/event-stream"}
CALL = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "get_resume_line", "arguments": {"resume_id": RESUME_ID, "n": 2}},
}


class NoEmbedder:
    model = "nomic-embed-text"

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise AssertionError("reading a line needs no model")


class OneLineStore:
    async def has(self, resume_id: str, embedding_model: str) -> bool:
        return True

    async def save(self, *args: Any) -> None:
        raise AssertionError("the tools never write")

    async def search(
        self, resume_id: str, vector: Sequence[float], k: int
    ) -> list[ResumeLineMatch]:
        return []

    async def get_line(self, resume_id: str, n: int) -> ResumeLine | None:
        return LINE


def _client(
    base_url: str = "http://127.0.0.1:8002",
    allowed_hosts: str = "",
    lookup: ResumeLookup | None = None,
) -> TestClient:
    # A new app each time: the server's session manager can be started once only.
    settings = load_settings({"MCP_ALLOWED_HOSTS": allowed_hosts})
    app = create_app(lookup or ResumeLookup(NoEmbedder(), OneLineStore()), settings)
    return TestClient(app, base_url=base_url)


def test_health_answers_without_the_protocol() -> None:
    with _client() as client:
        response = client.get("/health")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


@pytest.mark.parametrize("base_url", ["http://127.0.0.1:8002", "http://localhost:8002"])
def test_one_post_is_one_tool_call_answered_as_json(base_url: str) -> None:
    with _client(base_url) as client:
        response = client.post("/mcp", json=CALL, headers=HEADERS)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert "mcp-session-id" not in response.headers
    result = response.json()["result"]
    assert (result["isError"], result["structuredContent"]) == (
        False,
        {"result": LINE.model_dump()},
    )


def test_a_call_from_a_web_page_or_another_host_name_is_refused() -> None:
    """A page in the user's browser must not reach a server that listens on their machine."""
    with _client() as client:
        from_a_page = client.post(
            "/mcp", json=CALL, headers=HEADERS | {"origin": "http://evil.test"}
        )
    with _client("http://evil.test") as client:
        other_name = client.post("/mcp", json=CALL, headers=HEADERS)

    assert (from_a_page.status_code, other_name.status_code) == (403, 421)


def test_another_host_name_is_answered_only_when_it_is_allowed_and_the_check_stays_on() -> None:
    with _client("https://tools.example.com", allowed_hosts="tools.example.com") as client:
        allowed = client.post("/mcp", json=CALL, headers=HEADERS)
        own_page = client.post(
            "/mcp", json=CALL, headers=HEADERS | {"origin": "https://tools.example.com"}
        )
        other_page = client.post(
            "/mcp", json=CALL, headers=HEADERS | {"origin": "http://evil.test"}
        )
    with _client("http://evil.test", allowed_hosts="tools.example.com") as client:
        other_name = client.post("/mcp", json=CALL, headers=HEADERS)

    assert (allowed.status_code, own_page.status_code) == (200, 200)
    assert (other_page.status_code, other_name.status_code) == (403, 421)


@pytest.mark.parametrize(
    ("allowed_hosts", "host"),
    [
        ("", "localhost.evil.test:8002"),
        ("", "127.0.0.1.evil.test"),
        ("*", "evil.test"),
        (":*", "evil.test"),
        (" , ,", "evil.test"),
        ("tools.example.com", "tools.example.com.evil.test"),
    ],
)
def test_no_look_alike_name_and_no_wildcard_gets_past_the_host_check(
    allowed_hosts: str, host: str
) -> None:
    with _client(f"http://{host}", allowed_hosts=allowed_hosts) as client:
        response = client.post("/mcp", json=CALL, headers=HEADERS)

    assert response.status_code == 421


def test_a_page_on_a_look_alike_site_is_refused() -> None:
    with _client() as client:
        response = client.post(
            "/mcp", json=CALL, headers=HEADERS | {"origin": "http://localhost.evil.test"}
        )

    assert response.status_code == 403


def test_a_call_that_carries_a_trace_context_gets_its_tool_span_in_that_trace() -> None:
    """Over real HTTP and with no span around the test: only the request can carry the trace."""
    telemetry, exporter = in_memory_telemetry()
    lookup = ResumeLookup(NoEmbedder(), OneLineStore(), telemetry.tracer("test"))
    trace_id, caller_span_id = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"
    traced = {
        **CALL,
        "params": {
            **CALL["params"],
            "_meta": {"traceparent": f"00-{trace_id}-{caller_span_id}-01"},
        },
    }

    with _client(lookup=lookup) as client:
        untraced = client.post("/mcp", json=CALL, headers=HEADERS)
        response = client.post("/mcp", json=traced, headers=HEADERS)

    assert (untraced.status_code, response.status_code) == (200, 200)
    first, second = exporter.get_finished_spans()
    assert first.name == second.name == "execute_tool get_resume_line"
    assert format(first.context.trace_id, "032x") != trace_id
    assert format(second.context.trace_id, "032x") == trace_id


def test_the_default_app_is_wired_from_the_environment_and_starts_without_its_neighbours(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing is asked of Dapr, the model or the database until a tool is called."""
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.setenv("DAPR_HTTP_PORT", "9")  # nothing listens there
    monkeypatch.setenv("MODEL_BASE_URL", "http://127.0.0.1:9/v1")

    with TestClient(create_app(), base_url="http://127.0.0.1:8002") as client:
        health = client.get("/health")
        listed = client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=HEADERS
        )
        call = client.post("/mcp", json=CALL, headers=HEADERS)

    assert health.status_code == 200
    assert {tool["name"] for tool in listed.json()["result"]["tools"]} == {
        "search_resume",
        "get_resume_line",
    }
    # The first real call is the one that needs the sidecar, and it says so.
    result = call.json()["result"]
    assert result["isError"] is True
    assert "Could not reach Dapr to read the secret documentdb-uri" in result["content"][0]["text"]
