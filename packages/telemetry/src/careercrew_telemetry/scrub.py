"""Keep untrusted text out of exported spans.

Instrumentation records what a caller sent (the URL path and query, the `Host` header) and the
message and stack trace of exceptions. Anyone can put text there, and people and AI assistants
read traces while troubleshooting. Only attributes known to hold names, IDs and counts leave
the process; events and status messages are dropped.
"""

from collections.abc import Sequence

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import SpanKind, Status

from careercrew_telemetry.run_scope import (
    COACH_ANSWERED_ATTRIBUTE,
    RUN_ID_ATTRIBUTE,
    SAFETY_FLAGGED_ATTRIBUTE,
)

_SAFE_ATTRIBUTES = frozenset(
    {
        RUN_ID_ATTRIBUTE,
        SAFETY_FLAGGED_ATTRIBUTE,
        COACH_ANSWERED_ATTRIBUTE,
        "error.type",
        "http.method",
        "http.request.method",
        "http.response.status_code",
        "http.route",
        "http.status_code",
        "network.protocol.version",
    }
)
_SAFE_PREFIXES = ("gen_ai.",)
# Where a call went is ours to choose on a client span; on a server span it is the caller's
# `Host` header.
_SAFE_ON_OUR_OWN_CALLS = frozenset({"server.address", "server.port"})


class ScrubbingSpanExporter(SpanExporter):
    """Passes spans on to `exporter` without attributes, events or messages that may hold input."""

    def __init__(self, exporter: SpanExporter) -> None:
        self._exporter = exporter

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._exporter.export([_scrubbed(span) for span in spans])

    def shutdown(self) -> None:
        self._exporter.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._exporter.force_flush(timeout_millis)


def _scrubbed(span: ReadableSpan) -> ReadableSpan:
    attributes = {
        key: value for key, value in (span.attributes or {}).items() if _is_safe(key, span.kind)
    }
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=attributes,
        links=span.links,
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def _is_safe(key: str, kind: SpanKind) -> bool:
    if key in _SAFE_ATTRIBUTES or key.startswith(_SAFE_PREFIXES):
        return True
    return key in _SAFE_ON_OUR_OWN_CALLS and kind is not SpanKind.SERVER
