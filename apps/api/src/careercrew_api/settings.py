"""API configuration. Every value comes from environment variables (see `.env.example`)."""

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
    decisions_topic: str
    statestore: str
    events_poll_seconds: float


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env` (the process environment by default).

    `dapr run` sets `DAPR_HTTP_PORT` for the app, so the default only matters outside Dapr.
    """
    source = os.environ if env is None else env
    return Settings(
        dapr_base_url=sidecar_base_url(source),
        pubsub=source.get("DAPR_PUBSUB", "jobs"),
        jobs_topic=source.get("JOBS_TOPIC", "runs"),
        decisions_topic=source.get("DECISIONS_TOPIC", "decisions"),
        statestore=source.get("DAPR_STATESTORE", "statestore"),
        events_poll_seconds=_seconds(source.get("EVENTS_POLL_SECONDS", "1")),
    )


def _seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"EVENTS_POLL_SECONDS must be a positive number, got {value!r}")
    return seconds
