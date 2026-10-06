"""Dapr adapters shared by the services. They talk to the sidecar over HTTP with `httpx`.

`careercrew_dapr.checkpoints` is imported by name where it is needed (the Worker): it loads
Agent Framework, which the API has no use for.
"""

from careercrew_dapr.sidecar import dapr_error_code, sidecar_base_url
from careercrew_dapr.state import DaprRunStateStore

__all__ = ["DaprRunStateStore", "dapr_error_code", "sidecar_base_url"]
