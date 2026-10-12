"""Worker configuration. Every value comes from environment variables (see `.env.example`)."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass

from careercrew_dapr import sidecar_base_url

# A resume line this close in meaning to a requirement, or closer, counts as evidence for it.
# Measured with `nomic-embed-text` on the sample resume (`evals/test_match.py`).
DEFAULT_MATCH_MIN_SCORE = "0.55"


@dataclass(frozen=True)
class Settings:
    dapr_base_url: str
    pubsub: str
    jobs_topic: str
    decisions_topic: str
    statestore: str
    files: str
    secrets: str
    model_provider: str
    model_base_url: str
    model: str
    model_reasoning_effort: str | None
    tailor_model: str
    critic_model: str
    safety_model: str
    embedding_model: str
    model_timeout_seconds: float
    documentdb_database: str
    documentdb_uri_secret: str
    mcp_url: str
    mcp_timeout_seconds: float
    match_min_score: float
    coach_url: str
    coach_timeout_seconds: float


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env` (the process environment by default)."""
    source = os.environ if env is None else env
    tailor_model = source.get("MODEL_TAILOR", "qwen3:4b")
    critic_model = source.get("MODEL_CRITIC", "phi4-mini")
    # The Critic is there to catch the Tailor's mistakes, so it must not share them
    # (AGENTS.md §3). A family cannot be read from a name; the same model can be refused.
    if tailor_model.strip().casefold() == critic_model.strip().casefold():
        raise ValueError("MODEL_CRITIC must not be the same model as MODEL_TAILOR")
    return Settings(
        dapr_base_url=sidecar_base_url(source),
        pubsub=source.get("DAPR_PUBSUB", "jobs"),
        jobs_topic=source.get("JOBS_TOPIC", "runs"),
        decisions_topic=source.get("DECISIONS_TOPIC", "decisions"),
        statestore=source.get("DAPR_STATESTORE", "statestore"),
        files=source.get("DAPR_FILES", "files"),
        secrets=source.get("DAPR_SECRETS", "secrets"),
        model_provider=source.get("MODEL_PROVIDER", "ollama"),
        model_base_url=source.get("MODEL_BASE_URL", "http://localhost:11434/v1"),
        model=source.get("MODEL_READER", "qwen3:4b"),
        model_reasoning_effort=source.get("MODEL_REASONING_EFFORT", "").strip() or None,
        tailor_model=tailor_model,
        critic_model=critic_model,
        safety_model=source.get("MODEL_SAFETY", "careercrew-guard"),
        embedding_model=source.get("MODEL_EMBEDDING", "nomic-embed-text"),
        model_timeout_seconds=_seconds("MODEL_TIMEOUT_SECONDS", source, "300"),
        documentdb_database=source.get("DOCUMENTDB_DATABASE", "careercrew"),
        # The name of the secret that holds the address, never the address itself.
        documentdb_uri_secret=source.get("DOCUMENTDB_URI_SECRET", "documentdb-uri"),
        mcp_url=source.get("MCP_URL", "http://127.0.0.1:8002/mcp"),
        # One tool call; the first one after a chat model was in use waits for a model swap.
        mcp_timeout_seconds=_seconds("MCP_TIMEOUT_SECONDS", source, "60"),
        match_min_score=_score(source.get("MATCH_MIN_SCORE", DEFAULT_MATCH_MIN_SCORE)),
        # The Interview Coach's address; its Agent Card says where the messages go.
        coach_url=source.get("COACH_URL", "http://127.0.0.1:8003").rstrip("/"),
        # One call covers a model call for each gap.
        coach_timeout_seconds=_seconds("COACH_TIMEOUT_SECONDS", source, "300"),
    )


def _seconds(name: str, source: Mapping[str, str], default: str) -> float:
    value = source.get(name, default)
    try:
        seconds = float(value)
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{name} must be a positive number, got {value!r}")
    return seconds


def _score(value: str) -> float:
    try:
        score = float(value)
    except ValueError:
        score = math.nan
    if not 0 <= score <= 1:
        raise ValueError(f"MATCH_MIN_SCORE must be a number from 0 to 1, got {value!r}")
    return score
