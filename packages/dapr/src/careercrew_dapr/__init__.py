"""Dapr adapters shared by the services. They talk to the sidecar over HTTP with `httpx`.

`careercrew_dapr.checkpoints` is imported by name where it is needed (the Worker): it loads
Agent Framework, which the API has no use for.
"""

from careercrew_dapr.events import DaprRunEventLog
from careercrew_dapr.files import DaprFileStore
from careercrew_dapr.secrets import DaprSecretError, read_secret
from careercrew_dapr.sidecar import dapr_error_code, sidecar_base_url
from careercrew_dapr.state import DaprRunStateStore

__all__ = [
    "DaprFileStore",
    "DaprRunEventLog",
    "DaprRunStateStore",
    "DaprSecretError",
    "dapr_error_code",
    "read_secret",
    "sidecar_base_url",
]
