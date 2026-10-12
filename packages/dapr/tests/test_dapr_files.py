import asyncio
import json

import httpx
import pytest

from careercrew_dapr import DaprFileStore
from careercrew_ports import FileStoreError

KEY = "resumes/me.docx"
# What the sidecar answered for a blob that is not there (Dapr 1.x, Azurite, 9 Oct 2026).
MISSING = {
    "errorCode": "ERR_INVOKE_OUTPUT_BINDING",
    "message": "error invoking output binding files: blob not found",
}


def _read(transport: httpx.MockTransport) -> bytes | None:
    async def run() -> bytes | None:
        async with httpx.AsyncClient(transport=transport, base_url="http://dapr.test") as client:
            return await DaprFileStore(client, binding="files").read(KEY)

    return asyncio.run(run())


def test_read_asks_the_binding_for_the_blob_and_returns_its_bytes() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"PK\x03\x04 not text")

    assert _read(httpx.MockTransport(handler)) == b"PK\x03\x04 not text"
    assert (seen[0].method, seen[0].url.path) == ("POST", "/v1.0/bindings/files")
    assert json.loads(seen[0].content) == {"operation": "get", "metadata": {"blobName": KEY}}


def test_a_missing_blob_is_none() -> None:
    assert _read(httpx.MockTransport(lambda _: httpx.Response(500, json=MISSING))) is None


def test_another_binding_error_names_the_status_and_dapr_code_only() -> None:
    error = {"errorCode": "ERR_INVOKE_OUTPUT_BINDING", "message": f"timeout reading {KEY}"}
    transport = httpx.MockTransport(lambda _: httpx.Response(500, json=error))

    with pytest.raises(FileStoreError, match=r"500 ERR_INVOKE_OUTPUT_BINDING") as raised:
        _read(transport)

    assert KEY not in str(raised.value)


def test_an_unreachable_sidecar_is_a_file_store_error() -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(FileStoreError, match="ConnectError"):
        _read(httpx.MockTransport(unreachable))


def _write(transport: httpx.MockTransport, content: bytes = b"PK\x03\x04 a docx") -> None:
    async def run() -> None:
        async with httpx.AsyncClient(transport=transport, base_url="http://dapr.test") as client:
            await DaprFileStore(client, binding="files").write("tailored/abc.docx", content)

    asyncio.run(run())


def test_write_sends_the_bytes_as_base64_under_the_files_name() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"blobName": "tailored/abc.docx"})

    _write(httpx.MockTransport(handler))

    assert (seen[0].method, seen[0].url.path) == ("POST", "/v1.0/bindings/files")
    assert json.loads(seen[0].content) == {
        "operation": "create",
        "metadata": {"blobName": "tailored/abc.docx"},
        "data": "UEsDBCBhIGRvY3g=",
    }


def test_a_write_the_binding_refuses_names_the_status_and_dapr_code_only() -> None:
    refused = httpx.Response(500, json={"errorCode": "ERR_INVOKE_OUTPUT_BINDING", "message": "x"})

    with pytest.raises(FileStoreError, match="write a file: HTTP 500 ERR_INVOKE_OUTPUT_BINDING"):
        _write(httpx.MockTransport(lambda _: refused))


def test_an_unreachable_sidecar_on_write_is_a_file_store_error() -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(FileStoreError, match="write a file: ConnectError"):
        _write(httpx.MockTransport(unreachable))
