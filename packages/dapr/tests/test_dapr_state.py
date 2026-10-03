import asyncio
import json

import httpx
import pytest

from careercrew_contracts import RunState, RunStatus
from careercrew_dapr import DaprRunStateStore, sidecar_base_url
from careercrew_ports import RunStateError

RUN_ID = "0123456789abcdef0123456789abcdef"
STATE = RunState(run_id=RUN_ID, status=RunStatus.SUCCEEDED, result="A summary.")


def _save(transport: httpx.MockTransport, state: RunState) -> None:
    async def run() -> None:
        async with httpx.AsyncClient(transport=transport, base_url="http://dapr.test") as client:
            await DaprRunStateStore(client, store="statestore").save(state)

    asyncio.run(run())


def _get(transport: httpx.MockTransport, run_id: str) -> RunState | None:
    async def run() -> RunState | None:
        async with httpx.AsyncClient(transport=transport, base_url="http://dapr.test") as client:
            return await DaprRunStateStore(client, store="statestore").get(run_id)

    return asyncio.run(run())


def _unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def test_save_posts_the_state_under_its_run_id() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    _save(httpx.MockTransport(handler), STATE)

    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert seen[0].url.path == "/v1.0/state/statestore"
    assert json.loads(seen[0].content) == [{"key": RUN_ID, "value": STATE.model_dump(mode="json")}]


def test_save_error_status_names_the_status_and_dapr_code() -> None:
    error = {"errorCode": "ERR_STATE_STORE_NOT_FOUND", "message": "state store is not found"}
    transport = httpx.MockTransport(lambda _: httpx.Response(400, json=error))

    with pytest.raises(RunStateError, match=r"400.*ERR_STATE_STORE_NOT_FOUND") as raised:
        _save(transport, STATE)

    assert "A summary." not in str(raised.value)


def test_save_with_unreachable_sidecar_raises_run_state_error() -> None:
    with pytest.raises(RunStateError, match="ConnectError"):
        _save(httpx.MockTransport(_unreachable), STATE)


def test_get_returns_the_saved_state() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=STATE.model_dump(mode="json"))

    assert _get(httpx.MockTransport(handler), RUN_ID) == STATE
    assert seen[0].method == "GET"
    assert seen[0].url.path == f"/v1.0/state/statestore/{RUN_ID}"


def test_get_returns_none_for_an_unknown_run() -> None:
    assert _get(httpx.MockTransport(lambda _: httpx.Response(204)), RUN_ID) is None


def test_get_escapes_the_run_id_in_the_path() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    _get(httpx.MockTransport(handler), "a/../b?c")

    assert seen[0].url.raw_path == b"/v1.0/state/statestore/a%2F..%2Fb%3Fc"


def test_get_error_status_raises_run_state_error() -> None:
    with pytest.raises(RunStateError, match="500"):
        _get(httpx.MockTransport(lambda _: httpx.Response(500)), RUN_ID)


def test_get_with_unreachable_sidecar_raises_run_state_error() -> None:
    with pytest.raises(RunStateError, match="ConnectError"):
        _get(httpx.MockTransport(_unreachable), RUN_ID)


def test_get_with_a_stored_value_of_the_wrong_shape_raises_run_state_error() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"unexpected": "shape"}))

    with pytest.raises(RunStateError, match="not a valid RunState"):
        _get(transport, RUN_ID)


def test_sidecar_base_url_defaults_to_the_local_dapr_port() -> None:
    assert sidecar_base_url({}) == "http://127.0.0.1:3500"
    assert sidecar_base_url({"DAPR_HTTP_PORT": "3600"}) == "http://127.0.0.1:3600"


@pytest.mark.parametrize("port", ["", "abc", "0", "70000"])
def test_sidecar_base_url_rejects_an_invalid_port(port: str) -> None:
    with pytest.raises(ValueError, match="DAPR_HTTP_PORT"):
        sidecar_base_url({"DAPR_HTTP_PORT": port})
