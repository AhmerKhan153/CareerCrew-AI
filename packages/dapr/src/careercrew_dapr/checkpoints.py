"""Dapr adapter for Agent Framework's `CheckpointStorage`: workflow checkpoints in a state store.

Checkpoints are stored as plain JSON. The framework's own file and Cosmos stores fall back to
`pickle` for anything that is not JSON; here such a value is refused instead. The messages
between steps are contracts (Pydantic models), written as `{"__contract__": name, "value": ...}`
and validated again when read, so only the classes passed as `contracts` can come back.

A workflow that waits for a person keeps its question in the checkpoint as a pending request.
It is written as `{"__request__": ...}` with the question as a contract and the name of the
contract the answer must be; both must be among `contracts`.
"""

from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import quote

import httpx
from agent_framework import (
    WorkflowCheckpoint,
    WorkflowCheckpointException,
    WorkflowEvent,
    WorkflowMessage,
)
from pydantic import BaseModel, ValidationError

from careercrew_dapr.sidecar import dapr_error_code
from careercrew_ports import CheckpointStoreError

_CONTRACT = "__contract__"
_MESSAGE = "__message__"
_REQUEST = "__request__"
_RESERVED = frozenset({_CONTRACT, _MESSAGE, _REQUEST})
_MESSAGE_FIELDS = ("source_id", "target_id", "trace_contexts", "source_span_ids")


class DaprCheckpointStoreError(WorkflowCheckpointException, CheckpointStoreError):
    """Dapr or the state store behind it did not answer, or refused the call.

    Both a framework checkpoint error, so the framework handles it as one, and the port's
    error, so the caller can tell an outage from a checkpoint that is missing or not valid.
    """


class DaprCheckpointStorage:
    """Keeps the checkpoints of one run in a Dapr state store component.

    A state store cannot list its keys, so the run has an index key: one entry per checkpoint
    (its ID and workflow name) in the order they were saved. The last one is the latest.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        store: str,
        run_id: str,
        contracts: Iterable[type[BaseModel]],
    ) -> None:
        self._client = client
        self._path = f"/v1.0/state/{store}"
        self._run_id = run_id
        self._contracts = {contract.__name__: contract for contract in contracts}

    async def save(self, checkpoint: WorkflowCheckpoint) -> str:
        """Store the checkpoint and add it to the run's index; return its ID."""
        value = self._encode_checkpoint(checkpoint)
        checkpoint_id = checkpoint.checkpoint_id
        entry = {"checkpoint_id": checkpoint_id, "workflow_name": checkpoint.workflow_name}
        index = [item for item in await self._index() if item["checkpoint_id"] != checkpoint_id]
        # Two calls, checkpoint first: the index must never name a checkpoint that is not there.
        await self._write(self._checkpoint_key(checkpoint_id), value, "save a checkpoint")
        await self._write(self._index_key(), [*index, entry], "save the checkpoint index")
        return checkpoint_id

    async def load(self, checkpoint_id: str) -> WorkflowCheckpoint:
        """Return the checkpoint, or raise `WorkflowCheckpointException` when there is none."""
        checkpoint = await self._load(checkpoint_id)
        if checkpoint is None:
            raise WorkflowCheckpointException(f"No checkpoint found for run {self._run_id}")
        return checkpoint

    async def list_checkpoints(self, *, workflow_name: str) -> list[WorkflowCheckpoint]:
        ids = await self.list_checkpoint_ids(workflow_name=workflow_name)
        return [await self.load(checkpoint_id) for checkpoint_id in ids]

    async def delete(self, checkpoint_id: str) -> bool:
        """Remove the checkpoint; `False` when the run has no such checkpoint."""
        index = await self._index()
        remaining = [item for item in index if item["checkpoint_id"] != checkpoint_id]
        if len(remaining) == len(index):
            return False
        await self._write(self._index_key(), remaining, "save the checkpoint index")
        await self._send("DELETE", self._key_path(self._checkpoint_key(checkpoint_id)), "delete")
        return True

    async def get_latest(self, *, workflow_name: str) -> WorkflowCheckpoint | None:
        """The checkpoint saved last, skipping index entries whose checkpoint is gone."""
        for checkpoint_id in reversed(await self.list_checkpoint_ids(workflow_name=workflow_name)):
            checkpoint = await self._load(checkpoint_id)
            if checkpoint is not None:
                return checkpoint
        return None

    async def list_checkpoint_ids(self, *, workflow_name: str) -> list[str]:
        return [
            item["checkpoint_id"]
            for item in await self._index()
            if item["workflow_name"] == workflow_name
        ]

    def _checkpoint_key(self, checkpoint_id: str) -> str:
        """The store is shared (`keyPrefix: none`), so checkpoints get their own namespace."""
        return f"checkpoint:{self._run_id}:{checkpoint_id}"

    def _index_key(self) -> str:
        return f"checkpoints:{self._run_id}"

    def _key_path(self, key: str) -> str:
        return f"{self._path}/{quote(key, safe='')}"

    async def _load(self, checkpoint_id: str) -> WorkflowCheckpoint | None:
        stored = await self._read(self._checkpoint_key(checkpoint_id), "read a checkpoint")
        return None if stored is None else self._decode_checkpoint(stored)

    async def _write(self, key: str, value: Any, action: str) -> None:
        await self._send("POST", self._path, action, json=[{"key": key, "value": value}])

    async def _index(self) -> list[dict[str, str]]:
        stored = await self._read(self._index_key(), "read the checkpoint index")
        if stored is None:
            return []
        if not isinstance(stored, list) or not all(_is_index_entry(item) for item in stored):
            raise WorkflowCheckpointException(
                f"The checkpoint index of run {self._run_id} is not valid"
            )
        return stored

    async def _read(self, key: str, action: str) -> Any:
        response = await self._send("GET", self._key_path(key), action)
        if response.status_code == httpx.codes.NO_CONTENT or not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise WorkflowCheckpointException(
                f"Dapr returned something that is not JSON for run {self._run_id}"
            ) from None

    async def _send(self, method: str, path: str, action: str, json: Any = None) -> httpx.Response:
        try:
            response = await self._client.request(method, path, json=json)
        except httpx.HTTPError as exc:
            raise DaprCheckpointStoreError(
                f"Could not reach Dapr to {action} for run {self._run_id}: {type(exc).__name__}"
            ) from exc
        if response.is_error:
            raise DaprCheckpointStoreError(
                f"Dapr refused to {action} for run {self._run_id}: "
                f"HTTP {response.status_code} {dapr_error_code(response)}"
            )
        return response

    def _encode_checkpoint(self, checkpoint: WorkflowCheckpoint) -> dict[str, Any]:
        fields = checkpoint.to_dict()
        fields["pending_request_info_events"] = {
            request_id: self._encode_request(event)
            for request_id, event in (checkpoint.pending_request_info_events or {}).items()
        }
        fields["messages"] = self._encode(checkpoint.messages)
        fields["state"] = self._encode(checkpoint.state)
        fields["metadata"] = self._encode(checkpoint.metadata)
        return fields

    def _encode(self, value: Any) -> Any:
        if value is None or isinstance(value, str | int | float | bool):
            return value
        if isinstance(value, list):
            return [self._encode(item) for item in value]
        if isinstance(value, dict):
            if not all(isinstance(key, str) for key in value):
                raise WorkflowCheckpointException("Checkpoint dictionaries need text keys")
            if _RESERVED & value.keys():
                raise WorkflowCheckpointException("A checkpoint dictionary uses a reserved key")
            return {key: self._encode(item) for key, item in value.items()}
        if isinstance(value, WorkflowMessage):
            return {_MESSAGE: self._encode_message(value)}
        if isinstance(value, BaseModel) and self._contracts.get(type(value).__name__) is type(
            value
        ):
            return {_CONTRACT: type(value).__name__, "value": value.model_dump(mode="json")}
        # Only the type is named: the value may hold the posting or model output.
        raise WorkflowCheckpointException(
            f"Cannot store a {type(value).__name__} in a checkpoint: "
            "use JSON values or a registered contract"
        )

    def _encode_message(self, message: WorkflowMessage) -> dict[str, Any]:
        encoded = {name: getattr(message, name) for name in _MESSAGE_FIELDS}
        asked = message.original_request_info_event
        return {
            **encoded,
            "type": message.type.value,
            "data": self._encode(message.data),
            # An answer on its way to the step that asked travels with the question.
            "original_request": None if asked is None else self._encode_request(asked),
        }

    def _encode_request(self, event: WorkflowEvent[Any]) -> dict[str, Any]:
        answer = event.response_type
        if not isinstance(answer, type) or self._contracts.get(answer.__name__) is not answer:
            raise WorkflowCheckpointException(
                "A pending request must be answered with a registered contract"
            )
        return {
            _REQUEST: {
                "request_id": event.request_id,
                "source_executor_id": event.source_executor_id,
                "data": self._encode(event.data),
                "response_type": answer.__name__,
            }
        }

    def _decode_checkpoint(self, stored: Any) -> WorkflowCheckpoint:
        try:
            if not isinstance(stored, dict):
                raise TypeError("not an object")
            checkpoint = WorkflowCheckpoint.from_dict(self._decode(stored))
            if not _has_valid_shape(checkpoint):
                raise TypeError("wrong field types")
            return checkpoint
        except (WorkflowCheckpointException, ValidationError, LookupError, TypeError, ValueError):
            # `from None`: the errors quote the stored values, which must not reach logs.
            raise WorkflowCheckpointException(
                f"A checkpoint saved for run {self._run_id} is not valid"
            ) from None

    def _decode(self, value: Any) -> Any:
        if isinstance(value, list):
            return [self._decode(item) for item in value]
        if not isinstance(value, dict):
            return value
        if _CONTRACT in value:
            return self._contracts[value[_CONTRACT]].model_validate(value["value"])
        if _MESSAGE in value:
            return self._decode_message(value[_MESSAGE])
        if _REQUEST in value:
            return self._decode_request(value[_REQUEST])
        return {key: self._decode(item) for key, item in value.items()}

    def _decode_message(self, stored: Mapping[str, Any]) -> WorkflowMessage:
        fields = {name: stored[name] for name in _MESSAGE_FIELDS}
        message = WorkflowMessage.from_dict(
            {**fields, "type": stored["type"], "data": self._decode(stored["data"])}
        )
        asked = stored.get("original_request")
        if asked is not None:
            message.original_request_info_event = self._decode(asked)
        return message

    def _decode_request(self, stored: Mapping[str, Any]) -> WorkflowEvent[Any]:
        data = self._decode(stored["data"])
        if not isinstance(data, BaseModel):
            raise TypeError("a pending request must hold a contract")
        return WorkflowEvent.request_info(
            request_id=str(stored["request_id"]),
            source_executor_id=str(stored["source_executor_id"]),
            request_data=data,
            response_type=self._contracts[stored["response_type"]],
        )


def _has_valid_shape(checkpoint: WorkflowCheckpoint) -> bool:
    """`from_dict` accepts any value for any field; check the ones the framework relies on."""
    messages: Any = checkpoint.messages
    pending: Any = checkpoint.pending_request_info_events or {}
    return (
        isinstance(pending, dict)
        and all(
            isinstance(event, WorkflowEvent) and isinstance(event.data, BaseModel)
            for event in pending.values()
        )
        and isinstance(checkpoint.checkpoint_id, str)
        and isinstance(checkpoint.graph_signature_hash, str)
        and isinstance(checkpoint.iteration_count, int)
        and isinstance(checkpoint.state, dict)
        and isinstance(messages, dict)
        and all(
            isinstance(waiting, list)
            and all(isinstance(message, WorkflowMessage) for message in waiting)
            for waiting in messages.values()
        )
    )


def _is_index_entry(item: object) -> bool:
    return (
        isinstance(item, dict)
        and isinstance(item.get("checkpoint_id"), str)
        and isinstance(item.get("workflow_name"), str)
    )
