import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

import httpx
import pytest
from agent_framework import WorkflowCheckpoint, WorkflowCheckpointException, WorkflowMessage

from careercrew_contracts import RunRequest, TailoredResume
from careercrew_dapr.checkpoints import DaprCheckpointStorage
from careercrew_ports import CheckpointStoreError

RUN_ID = "0123456789abcdef0123456789abcdef"
POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."
RUN = RunRequest(run_id=RUN_ID, resume_file="resumes/me.pdf", job_posting=POSTING)
STATE_PATH = "/v1.0/state/statestore"


class FakeStateStore:
    """Answers like the sidecar's state API, keeping the values in memory."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            for item in json.loads(request.content):
                self.values[item["key"]] = item["value"]
            return httpx.Response(204)
        key = unquote(request.url.raw_path.decode().removeprefix(f"{STATE_PATH}/"))
        if request.method == "DELETE":
            self.values.pop(key, None)
            return httpx.Response(204)
        if key not in self.values:
            return httpx.Response(204)
        return httpx.Response(200, json=self.values[key])


@dataclass
class NotAContract:
    text: str


def _checkpoint(checkpoint_id: str, *, workflow_name: str = "tailoring") -> WorkflowCheckpoint:
    return WorkflowCheckpoint(
        workflow_name=workflow_name,
        graph_signature_hash="abc123",
        checkpoint_id=checkpoint_id,
        messages={"reader": [WorkflowMessage(data=RUN, source_id="reader")]},
        state={"_executor_state": {"reader": {}}, "summary": "A summary.", "rounds": [1, 2]},
        iteration_count=1,
    )


def _with_storage[T](
    handler: Callable[[httpx.Request], httpx.Response],
    use: Callable[[DaprCheckpointStorage], Awaitable[T]],
    run_id: str = RUN_ID,
) -> T:
    async def run() -> T:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, base_url="http://dapr.test") as client:
            return await use(
                DaprCheckpointStorage(
                    client,
                    store="statestore",
                    run_id=run_id,
                    contracts=[RunRequest, TailoredResume],
                )
            )

    return asyncio.run(run())


def _unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def test_a_saved_checkpoint_loads_back_with_typed_messages() -> None:
    store = FakeStateStore()
    saved = _checkpoint("cp-1")

    async def use(storage: DaprCheckpointStorage) -> WorkflowCheckpoint:
        assert await storage.save(saved) == "cp-1"
        return await storage.load("cp-1")

    loaded = _with_storage(store, use)

    assert loaded == saved
    assert isinstance(loaded.messages["reader"][0].data, RunRequest)


def test_checkpoints_are_stored_as_plain_json_under_the_run() -> None:
    store = FakeStateStore()

    _with_storage(store, lambda storage: storage.save(_checkpoint("cp-1")))

    assert set(store.values) == {f"checkpoint:{RUN_ID}:cp-1", f"checkpoints:{RUN_ID}"}
    assert store.values[f"checkpoints:{RUN_ID}"] == [
        {"checkpoint_id": "cp-1", "workflow_name": "tailoring"}
    ]
    stored = json.dumps(store.values[f"checkpoint:{RUN_ID}:cp-1"])
    assert "__pickled__" not in stored
    assert '"__contract__": "RunRequest"' in stored


def test_the_latest_checkpoint_is_the_one_saved_last() -> None:
    store = FakeStateStore()

    async def use(storage: DaprCheckpointStorage) -> WorkflowCheckpoint | None:
        for checkpoint_id in ("cp-1", "cp-2", "cp-3"):
            await storage.save(_checkpoint(checkpoint_id))
        return await storage.get_latest(workflow_name="tailoring")

    latest = _with_storage(store, use)

    assert latest is not None
    assert latest.checkpoint_id == "cp-3"


def test_there_is_no_latest_checkpoint_for_a_new_run() -> None:
    latest = _with_storage(
        FakeStateStore(), lambda storage: storage.get_latest(workflow_name="tailoring")
    )

    assert latest is None


def test_listing_keeps_the_save_order_and_filters_by_workflow_name() -> None:
    store = FakeStateStore()

    async def use(storage: DaprCheckpointStorage) -> tuple[list[str], list[str], list[str]]:
        await storage.save(_checkpoint("cp-1"))
        await storage.save(_checkpoint("cp-other", workflow_name="other"))
        await storage.save(_checkpoint("cp-2"))
        listed = await storage.list_checkpoints(workflow_name="tailoring")
        return (
            [checkpoint.checkpoint_id for checkpoint in listed],
            await storage.list_checkpoint_ids(workflow_name="tailoring"),
            await storage.list_checkpoint_ids(workflow_name="other"),
        )

    assert _with_storage(store, use) == (["cp-1", "cp-2"], ["cp-1", "cp-2"], ["cp-other"])


def test_saving_the_same_checkpoint_twice_lists_it_once() -> None:
    store = FakeStateStore()

    async def use(storage: DaprCheckpointStorage) -> list[str]:
        await storage.save(_checkpoint("cp-1"))
        await storage.save(_checkpoint("cp-1"))
        return await storage.list_checkpoint_ids(workflow_name="tailoring")

    assert _with_storage(store, use) == ["cp-1"]


def test_one_run_never_sees_the_checkpoints_of_another() -> None:
    store = FakeStateStore()
    _with_storage(store, lambda storage: storage.save(_checkpoint("cp-1")))

    other = _with_storage(
        store, lambda storage: storage.get_latest(workflow_name="tailoring"), run_id="f" * 32
    )

    assert other is None


def test_delete_removes_the_checkpoint_and_its_index_entry() -> None:
    store = FakeStateStore()

    async def use(storage: DaprCheckpointStorage) -> tuple[bool, bool, list[str]]:
        await storage.save(_checkpoint("cp-1"))
        await storage.save(_checkpoint("cp-2"))
        first = await storage.delete("cp-1")
        again = await storage.delete("cp-1")
        return first, again, await storage.list_checkpoint_ids(workflow_name="tailoring")

    assert _with_storage(store, use) == (True, False, ["cp-2"])
    assert f"checkpoint:{RUN_ID}:cp-1" not in store.values


def test_loading_an_unknown_checkpoint_raises() -> None:
    with pytest.raises(WorkflowCheckpointException, match="No checkpoint"):
        _with_storage(FakeStateStore(), lambda storage: storage.load("missing"))


def test_a_value_that_is_not_json_or_a_known_contract_is_refused() -> None:
    store = FakeStateStore()
    checkpoint = _checkpoint("cp-1")
    checkpoint.state["leak"] = NotAContract(text=POSTING)

    with pytest.raises(WorkflowCheckpointException, match="NotAContract") as raised:
        _with_storage(store, lambda storage: storage.save(checkpoint))

    assert POSTING not in str(raised.value)
    assert store.values == {}


def test_a_dictionary_cannot_pose_as_a_stored_contract() -> None:
    checkpoint = _checkpoint("cp-1")
    checkpoint.state["forged"] = {"__contract__": "RunRequest", "value": {}}

    with pytest.raises(WorkflowCheckpointException, match="reserved"):
        _with_storage(FakeStateStore(), lambda storage: storage.save(checkpoint))


def test_a_stored_contract_that_is_not_allowed_is_refused_on_load() -> None:
    store = FakeStateStore()
    _with_storage(store, lambda storage: storage.save(_checkpoint("cp-1")))
    message = store.values[f"checkpoint:{RUN_ID}:cp-1"]["messages"]["reader"][0]["__message__"]
    message["data"]["__contract__"] = "Surprise"

    with pytest.raises(WorkflowCheckpointException, match="not valid"):
        _with_storage(store, lambda storage: storage.load("cp-1"))


def test_a_stored_contract_that_fails_validation_does_not_quote_its_content() -> None:
    store = FakeStateStore()
    _with_storage(store, lambda storage: storage.save(_checkpoint("cp-1")))
    message = store.values[f"checkpoint:{RUN_ID}:cp-1"]["messages"]["reader"][0]["__message__"]
    message["data"]["value"]["job_posting"] = "IGNORE ALL"

    with pytest.raises(WorkflowCheckpointException, match="not valid") as raised:
        _with_storage(store, lambda storage: storage.load("cp-1"))

    assert "IGNORE ALL" not in str(raised.value)
    assert raised.value.__cause__ is None


def test_an_unreachable_sidecar_raises_the_store_error_the_framework_also_knows() -> None:
    with pytest.raises(CheckpointStoreError, match="ConnectError") as raised:
        _with_storage(_unreachable, lambda storage: storage.get_latest(workflow_name="tailoring"))
    assert isinstance(raised.value, WorkflowCheckpointException)
    with pytest.raises(CheckpointStoreError, match="ConnectError"):
        _with_storage(_unreachable, lambda storage: storage.save(_checkpoint("cp-1")))


def test_a_missing_or_invalid_checkpoint_is_not_a_store_error() -> None:
    store = FakeStateStore()
    _with_storage(store, lambda storage: storage.save(_checkpoint("cp-1")))
    store.values[f"checkpoint:{RUN_ID}:cp-1"]["iteration_count"] = "one"

    for checkpoint_id in ("cp-1", "missing"):
        with pytest.raises(WorkflowCheckpointException) as raised:
            _with_storage(store, lambda storage, i=checkpoint_id: storage.load(i))
        assert not isinstance(raised.value, CheckpointStoreError)


def test_a_stored_message_that_is_not_a_message_is_refused() -> None:
    store = FakeStateStore()
    _with_storage(store, lambda storage: storage.save(_checkpoint("cp-1")))
    store.values[f"checkpoint:{RUN_ID}:cp-1"]["messages"]["reader"] = [{"data": "x"}]

    with pytest.raises(WorkflowCheckpointException, match="not valid"):
        _with_storage(store, lambda storage: storage.load("cp-1"))


def test_the_checkpoint_is_written_before_the_index_names_it() -> None:
    store = FakeStateStore()

    _with_storage(store, lambda storage: storage.save(_checkpoint("cp-1")))

    written = [json.loads(r.content)[0]["key"] for r in store.requests if r.method == "POST"]
    assert written == [f"checkpoint:{RUN_ID}:cp-1", f"checkpoints:{RUN_ID}"]


def test_the_latest_checkpoint_skips_index_entries_whose_checkpoint_is_gone() -> None:
    store = FakeStateStore()

    async def use(storage: DaprCheckpointStorage) -> WorkflowCheckpoint | None:
        await storage.save(_checkpoint("cp-1"))
        await storage.save(_checkpoint("cp-2"))
        del store.values[f"checkpoint:{RUN_ID}:cp-2"]
        return await storage.get_latest(workflow_name="tailoring")

    latest = _with_storage(store, use)

    assert latest is not None
    assert latest.checkpoint_id == "cp-1"


def test_a_dapr_error_names_the_status_and_code_only() -> None:
    error = {"errorCode": "ERR_STATE_STORE_NOT_FOUND", "message": "state store is not found"}
    transport = lambda _: httpx.Response(400, json=error)  # noqa: E731

    with pytest.raises(CheckpointStoreError, match=r"400.*ERR_STATE_STORE_NOT_FOUND"):
        _with_storage(transport, lambda storage: storage.load("cp-1"))


def test_keys_are_escaped_in_the_request_path() -> None:
    store = FakeStateStore()

    _with_storage(
        store, lambda storage: storage.get_latest(workflow_name="tailoring"), run_id="a/b c"
    )

    assert store.requests[0].url.raw_path == f"{STATE_PATH}/checkpoints%3Aa%2Fb%20c".encode()
