"""OpenTelemetry for every service. The only package that imports the OpenTelemetry SDK."""

from opentelemetry.trace import Span, Tracer

from careercrew_telemetry.genai import chat_span, embeddings_span, record_token_usage
from careercrew_telemetry.run_scope import (
    COACH_ANSWERED_ATTRIBUTE,
    RUN_ID_ATTRIBUTE,
    SAFETY_FLAGGED_ATTRIBUTE,
    current_trace_id,
    run_scope,
)
from careercrew_telemetry.setup import Telemetry, setup_telemetry

__all__ = [
    "COACH_ANSWERED_ATTRIBUTE",
    "RUN_ID_ATTRIBUTE",
    "SAFETY_FLAGGED_ATTRIBUTE",
    "Span",
    "Telemetry",
    "Tracer",
    "chat_span",
    "current_trace_id",
    "embeddings_span",
    "record_token_usage",
    "run_scope",
    "setup_telemetry",
]
