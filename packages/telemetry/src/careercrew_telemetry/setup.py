"""Set up tracing for one service: where spans go and what is traced automatically."""

import os
import re
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi.telemetry import TelemetryConfig
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_NAMESPACE, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.trace import NoOpTracerProvider, Tracer

from careercrew_telemetry.run_scope import RunIdSpanProcessor
from careercrew_telemetry.scrub import ScrubbingSpanExporter

# The API's stream of a run's events: one request that stays open for minutes.
_EVENT_STREAM = re.compile(r"/runs/[0-9a-f]{32}/events")


def _is_untraced(scope: MutableMapping[str, Any]) -> bool:
    """Probes, Dapr's own start-up calls and the minutes-long event stream of a page that
    watches a run would bury the runs in the dashboard."""
    path = str(scope.get("path", ""))
    return (
        path == "/health" or path.startswith("/dapr/") or _EVENT_STREAM.fullmatch(path) is not None
    )


@dataclass(frozen=True)
class Telemetry:
    """One service's tracing. No provider is registered globally: each app (and test) has its own.

    How the trace context travels in headers is OpenTelemetry's process-wide default (W3C
    `traceparent`), which `OTEL_PROPAGATORS` can change.
    """

    _provider: TracerProvider | None

    @classmethod
    def disabled(cls) -> "Telemetry":
        """Tracing that records and sends nothing."""
        return cls(None)

    @property
    def enabled(self) -> bool:
        return self._provider is not None

    def tracer(self, name: str) -> Tracer:
        """A tracer for spans the code starts itself; `name` is the module that owns them."""
        provider = self._provider or NoOpTracerProvider()
        return provider.get_tracer(name)

    def fastapi_config(self) -> TelemetryConfig:
        """Pass to `FastAPI(telemetry=...)`: one server span for each request, continuing the
        caller's trace if it sent one.

        FastAPI's own exporters, metrics and logs stay off. Its logs would record the input of
        a failed validation, which is untrusted text.
        """
        return {
            "tracer_provider": self._provider,
            "tracing": self._provider is not None,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
            "exclude": _is_untraced,
        }

    def instrument_client(self, client: httpx.Client | httpx.AsyncClient) -> None:
        """Start a client span for each request and send the trace context with it."""
        if self._provider is None:
            return
        HTTPXClientInstrumentor.instrument_client(client, tracer_provider=self._provider)

    def shutdown(self) -> None:
        """Send any spans still waiting. Call once when the service stops.

        Blocks while it sends (seconds if the collector is down), so async code runs it in a thread.
        """
        if self._provider is not None:
            self._provider.shutdown()


def setup_telemetry(service_name: str, env: Mapping[str, str] | None = None) -> Telemetry:
    """Trace to `OTEL_EXPORTER_OTLP_ENDPOINT` (OTLP over gRPC); off when it is not set.

    `env` is the process environment by default.
    """
    source = os.environ if env is None else env
    endpoint = source.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        return Telemetry.disabled()
    return build_telemetry(service_name, source, OTLPSpanExporter(endpoint=endpoint), batch=True)


def build_telemetry(
    service_name: str, env: Mapping[str, str], exporter: SpanExporter, *, batch: bool
) -> Telemetry:
    """Tracing whose finished spans go, scrubbed, to `exporter`: in batches, or one by one."""
    scrubbing = ScrubbingSpanExporter(exporter)
    processor = BatchSpanProcessor(scrubbing) if batch else SimpleSpanProcessor(scrubbing)
    resource = Resource.create(
        {
            SERVICE_NAME: service_name,
            SERVICE_NAMESPACE: env.get("OTEL_SERVICE_NAMESPACE", "careercrew"),
        }
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(RunIdSpanProcessor())
    provider.add_span_processor(processor)
    return Telemetry(provider)
