"""Reads one secret from a Dapr secret store: a local file locally, Key Vault in Azure."""

from urllib.parse import quote

import httpx

from careercrew_dapr.sidecar import dapr_error_code


class DaprSecretError(Exception):
    """The secret could not be read. The message never holds a secret's value."""


async def read_secret(client: httpx.AsyncClient, store: str, name: str) -> str:
    """Return the secret `name` from the component `store`, or raise `DaprSecretError`."""
    try:
        response = await client.get(f"/v1.0/secrets/{store}/{quote(name, safe='')}")
    except httpx.HTTPError as exc:
        raise DaprSecretError(
            f"Could not reach Dapr to read the secret {name}: {type(exc).__name__}"
        ) from exc
    if response.is_error:
        raise DaprSecretError(
            f"Dapr refused to read the secret {name}: HTTP {response.status_code} "
            f"{dapr_error_code(response)}"
        )
    try:
        value = response.json().get(name)
    except (ValueError, AttributeError):
        value = None
    if not isinstance(value, str) or not value:
        raise DaprSecretError(f"The secret {name} is empty or not text")
    return value
