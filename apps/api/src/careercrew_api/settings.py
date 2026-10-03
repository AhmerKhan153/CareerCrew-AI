"""API configuration. Every value comes from environment variables (see `.env.example`)."""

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


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env` (the process environment by default).

    `dapr run` sets `DAPR_HTTP_PORT` for the app, so the default only matters outside Dapr.
    """
    source = os.environ if env is None else env
    return Settings(
        dapr_base_url=sidecar_base_url(source),
        pubsub=source.get("DAPR_PUBSUB", "jobs"),
        jobs_topic=source.get("JOBS_TOPIC", "runs"),
        statestore=source.get("DAPR_STATESTORE", "statestore"),
    )
