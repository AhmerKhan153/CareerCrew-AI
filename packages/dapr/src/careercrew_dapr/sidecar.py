"""Where the Dapr sidecar listens, and how to read its error replies."""

from collections.abc import Mapping

import httpx


def sidecar_base_url(env: Mapping[str, str]) -> str:
    """The sidecar's HTTP address. `dapr run` sets `DAPR_HTTP_PORT` for the app."""
    value = env.get("DAPR_HTTP_PORT", "3500")
    if not value.isdecimal() or not 0 < int(value) < 65536:
        raise ValueError(f"DAPR_HTTP_PORT must be a port number, got {value!r}")
    return f"http://127.0.0.1:{int(value)}"


def dapr_error_code(response: httpx.Response) -> str:
    """Dapr's own error code (e.g. `ERR_PUBSUB_NOT_FOUND`), never the request body."""
    try:
        body = response.json()
    except ValueError:
        return "(no error code)"
    code = body.get("errorCode") if isinstance(body, dict) else None
    return code if isinstance(code, str) else "(no error code)"
