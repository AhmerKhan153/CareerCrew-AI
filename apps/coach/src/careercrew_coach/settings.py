"""Coach configuration. Every value comes from environment variables (see `.env.example`)."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    public_url: str
    model_provider: str
    model_base_url: str
    model: str
    model_reasoning_effort: str | None
    model_timeout_seconds: float


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env` (the process environment by default)."""
    source = os.environ if env is None else env
    return Settings(
        # Where callers reach this service: it goes into the Agent Card they read first.
        public_url=source.get("COACH_PUBLIC_URL", "http://127.0.0.1:8003").rstrip("/"),
        model_provider=source.get("MODEL_PROVIDER", "ollama"),
        model_base_url=source.get("MODEL_BASE_URL", "http://localhost:11434/v1"),
        model=source.get("MODEL_COACH", "qwen3:4b"),
        model_reasoning_effort=source.get("MODEL_REASONING_EFFORT", "").strip() or None,
        model_timeout_seconds=_seconds(source.get("MODEL_TIMEOUT_SECONDS", "300")),
    )


def _seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"MODEL_TIMEOUT_SECONDS must be a positive number, got {value!r}")
    return seconds
