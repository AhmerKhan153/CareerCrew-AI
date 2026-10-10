import asyncio

import httpx
import pytest

from careercrew_dapr import DaprSecretError, read_secret

NAME = "documentdb-uri"
VALUE = "mongodb://user:hunter2@localhost:10260/"


def _read(transport: httpx.MockTransport) -> str:
    async def run() -> str:
        async with httpx.AsyncClient(transport=transport, base_url="http://dapr.test") as client:
            return await read_secret(client, store="secrets", name=NAME)

    return asyncio.run(run())


def test_read_secret_asks_the_store_and_returns_the_value() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={NAME: VALUE})

    assert _read(httpx.MockTransport(handler)) == VALUE
    assert (seen[0].method, seen[0].url.path) == ("GET", f"/v1.0/secrets/secrets/{NAME}")


def test_a_refused_secret_names_the_status_and_dapr_code() -> None:
    error = {"errorCode": "ERR_SECRET_GET", "message": f"secret {NAME} not found"}
    transport = httpx.MockTransport(lambda _: httpx.Response(500, json=error))

    with pytest.raises(DaprSecretError, match=rf"{NAME}: HTTP 500 ERR_SECRET_GET"):
        _read(transport)


@pytest.mark.parametrize("body", [{NAME: ""}, {NAME: 7}, {"other": VALUE}, [VALUE]])
def test_a_reply_without_the_secret_as_text_is_an_error_that_quotes_nothing(body: object) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))

    with pytest.raises(DaprSecretError, match="empty or not text") as raised:
        _read(transport)

    assert "hunter2" not in str(raised.value)


def test_an_unreachable_sidecar_is_a_secret_error() -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(DaprSecretError, match="ConnectError"):
        _read(httpx.MockTransport(unreachable))
