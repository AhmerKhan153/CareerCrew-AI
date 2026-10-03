"""API configuration. Every value comes from environment variables (see `.env.example`)."""

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    dapr_base_url: str
    pubsub: str
    jobs_topic: str


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env` (the process environment by default).

    `dapr run` sets `DAPR_HTTP_PORT` for the app, so the default only matters outside Dapr.
    """
    source = os.environ if env is None else env
    return Settings(
        dapr_base_url=f"http://127.0.0.1:{source.get('DAPR_HTTP_PORT', '3500')}",
        pubsub=source.get("DAPR_PUBSUB", "jobs"),
        jobs_topic=source.get("JOBS_TOPIC", "runs"),
    )
