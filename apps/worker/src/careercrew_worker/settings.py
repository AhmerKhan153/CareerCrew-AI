"""Worker configuration. Every value comes from environment variables (see `.env.example`)."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass

from careercrew_dapr import sidecar_base_url


@dataclass(frozen=True)
class Settings:
    dapr_base_url: str
    pubsub: str
    jobs_topic: str
    statestore: str
    files: str
    secrets: str
    model_provider: str
    model_base_url: str
    model: str
    model_reasoning_effort: str | None
    safety_model: str
    embedding_model: str
    model_timeout_seconds: float
    documentdb_database: str
    documentdb_uri_secret: str


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env` (the process environment by default)."""
    source = os.environ if env is None else env
    return Settings(
        dapr_base_url=sidecar_base_url(source),
        pubsub=source.get("DAPR_PUBSUB", "jobs"),
        jobs_topic=source.get("JOBS_TOPIC", "runs"),
        statestore=source.get("DAPR_STATESTORE", "statestore"),
        files=source.get("DAPR_FILES", "files"),
        secrets=source.get("DAPR_SECRETS", "secrets"),
        model_provider=source.get("MODEL_PROVIDER", "ollama"),
        model_base_url=source.get("MODEL_BASE_URL", "http://localhost:11434/v1"),
        model=source.get("MODEL_READER", "qwen3:4b"),
        model_reasoning_effort=source.get("MODEL_REASONING_EFFORT", "").strip() or None,
        safety_model=source.get("MODEL_SAFETY", "careercrew-guard"),
        embedding_model=source.get("MODEL_EMBEDDING", "nomic-embed-text"),
        model_timeout_seconds=_seconds(source.get("MODEL_TIMEOUT_SECONDS", "300")),
        documentdb_database=source.get("DOCUMENTDB_DATABASE", "careercrew"),
        # The name of the secret that holds the address, never the address itself.
        documentdb_uri_secret=source.get("DOCUMENTDB_URI_SECRET", "documentdb-uri"),
    )


def _seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"MODEL_TIMEOUT_SECONDS must be a positive number, got {value!r}")
    return seconds
