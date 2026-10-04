"""Tracing for tests: spans are kept in memory instead of being sent anywhere."""

from collections.abc import Mapping

from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from careercrew_telemetry.setup import Telemetry, build_telemetry


def in_memory_telemetry(
    service_name: str = "test", env: Mapping[str, str] | None = None
) -> tuple[Telemetry, InMemorySpanExporter]:
    """Tracing plus the exporter to read finished spans from (`get_finished_spans()`)."""
    exporter = InMemorySpanExporter()
    return build_telemetry(service_name, env or {}, SimpleSpanProcessor(exporter)), exporter
