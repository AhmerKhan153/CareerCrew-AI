"""MCP server configuration. Every value comes from environment variables (see `.env.example`)."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass

from careercrew_dapr import sidecar_base_url


@dataclass(frozen=True)
class Settings:
    allowed_hosts: tuple[str, ...]
    dapr_base_url: str
    secrets: str
    model_provider: str
    model_base_url: str
    embedding_model: str
    model_timeout_seconds: float
    documentdb_database: str
    documentdb_uri_secret: str


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env` (the process environment by default)."""
    source = os.environ if env is None else env
    return Settings(
        # Host names the server answers to besides this machine's own; see `main.py`.
        allowed_hosts=_names(source.get("MCP_ALLOWED_HOSTS", "")),
        dapr_base_url=sidecar_base_url(source),
        secrets=source.get("DAPR_SECRETS", "secrets"),
        model_provider=source.get("MODEL_PROVIDER", "ollama"),
        model_base_url=source.get("MODEL_BASE_URL", "http://localhost:11434/v1"),
        # Must be the model the Worker stored the lines with: vectors of two models cannot
        # be compared.
        embedding_model=source.get("MODEL_EMBEDDING", "nomic-embed-text"),
        model_timeout_seconds=_seconds(source.get("MODEL_TIMEOUT_SECONDS", "300")),
        documentdb_database=source.get("DOCUMENTDB_DATABASE", "careercrew"),
        # The name of the secret that holds the address, never the address itself.
        documentdb_uri_secret=source.get("DOCUMENTDB_URI_SECRET", "documentdb-uri"),
    )


def _names(value: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in value.split(",") if name.strip())


def _seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"MODEL_TIMEOUT_SECONDS must be a positive number, got {value!r}")
    return seconds
