"""Set up tracing for one service: where spans go and what is traced automatically."""

import os
from collections.abc import Mapping
from dataclasses import dataclass

import httpx
from fastapi import FastAPI
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_NAMESPACE, Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import NoOpTracerProvider, Tracer

from careercrew_telemetry.run_scope import RunIdSpanProcessor

# Probes and Dapr's own start-up calls would bury the runs in the dashboard.
_UNTRACED_URLS = "/health$,/dapr/"


@dataclass(frozen=True)
class Telemetry:
    """One service's tracing. Nothing is registered globally, so each app (and test) has its own."""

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

    def instrument_app(self, app: FastAPI) -> None:
        """Start a server span for each request, continuing the caller's trace if it sent one."""
        if self._provider is None:
            return
        FastAPIInstrumentor.instrument_app(
            app,
            tracer_provider=self._provider,
            excluded_urls=_UNTRACED_URLS,
            exclude_spans=["receive", "send"],
        )

    def instrument_client(self, client: httpx.Client | httpx.AsyncClient) -> None:
        """Start a client span for each request and send the trace context with it."""
        if self._provider is None:
            return
        HTTPXClientInstrumentor.instrument_client(client, tracer_provider=self._provider)

    def shutdown(self) -> None:
        """Send any spans still waiting. Call once when the service stops."""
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
    exporter = OTLPSpanExporter(endpoint=endpoint)
    return build_telemetry(service_name, source, BatchSpanProcessor(exporter))


def build_telemetry(
    service_name: str, env: Mapping[str, str], processor: SpanProcessor
) -> Telemetry:
    """Tracing whose finished spans go to `processor`."""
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
