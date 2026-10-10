import asyncio
from contextlib import AsyncExitStack

import httpx
import pytest

from careercrew_documentdb import resume_store_from_secret
from careercrew_ports import ResumeStoreError

STORE = "secrets"
NAME = "documentdb-uri"


def _run(handler: httpx.MockTransport, *, use: bool) -> None:
    """Build the store over a fake sidecar and, with `use`, ask it one question."""

    async def run() -> None:
        async with (
            httpx.AsyncClient(base_url="http://dapr.test", transport=handler) as dapr,
            AsyncExitStack() as connections,
        ):
            store = resume_store_from_secret(
                dapr,
                secret_store=STORE,
                secret_name=NAME,
                database_name="careercrew",
                connections=connections,
            )
            if use:
                await store.has("9f2c", "nomic-embed-text")

    asyncio.run(run())


def _refusing(seen: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(403, json={"errorCode": "ERR_PERMISSION_DENIED"})

    return httpx.MockTransport(handler)


def test_nothing_is_read_until_the_store_is_used() -> None:
    seen: list[str] = []

    _run(_refusing(seen), use=False)

    assert seen == []


def test_a_secret_that_cannot_be_read_is_a_store_error_that_names_the_secret() -> None:
    seen: list[str] = []

    with pytest.raises(ResumeStoreError, match="the secret documentdb-uri: HTTP 403"):
        _run(_refusing(seen), use=True)

    assert seen == ["/v1.0/secrets/secrets/documentdb-uri"]


def test_a_secret_that_is_not_an_address_is_a_store_error_without_its_value() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={NAME: "postgres://user:hunter2@host/db"})
    )

    with pytest.raises(
        ResumeStoreError, match="documentdb-uri is not a database address"
    ) as raised:
        _run(transport, use=True)

    assert "hunter2" not in str(raised.value)
    assert raised.value.__cause__ is None
