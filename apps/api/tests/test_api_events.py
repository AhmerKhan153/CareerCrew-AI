import asyncio
import json
from datetime import UTC, datetime

import pytest
from ag_ui.core import BaseEvent
from fastapi.testclient import TestClient

from careercrew_api.events import (
    KEEP_ALIVE,
    KEEP_ALIVE_SECONDS,
    MAX_IDLE_SECONDS,
    agui_stream,
    sse_lines,
    to_agui,
)
from careercrew_api.main import create_app
from careercrew_api.settings import load_settings
from careercrew_contracts import RunEvent, RunEventType, RunState, RunStatus
from careercrew_ports import RunEventError, RunStateError

RUN_ID = "0123456789abcdef0123456789abcdef"
TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
AT = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
AT_MS = int(AT.timestamp() * 1000)


def _event(kind: RunEventType, step: str | None = None, detail: str = "") -> RunEvent:
    return RunEvent(run_id=RUN_ID, type=kind, step=step, detail=detail, at=AT, trace_id=TRACE_ID)


STARTED = _event(RunEventType.RUN_STARTED)
READER_ON = _event(RunEventType.STEP_STARTED, "reader")
READER_OFF = _event(RunEventType.STEP_FINISHED, "reader")
CRITIC_ON = _event(RunEventType.STEP_STARTED, "critic", "round 2")
FINISHED = _event(RunEventType.RUN_FINISHED)
FAILED = _event(RunEventType.RUN_ERROR, detail="Could not reach the model: APITimeoutError")


class ScriptedLog:
    """Shows one more batch of events on each read, as a run that is going on would."""

    def __init__(self, *batches: list[RunEvent]) -> None:
        self._batches = list(batches)
        self._shown: list[RunEvent] = []
        self.error: Exception | None = None

    async def append(self, event: RunEvent) -> None:
        raise AssertionError("the API only reads")

    async def read(self, run_id: str) -> list[RunEvent]:
        if self.error is not None:
            raise self.error
        if self._batches:
            self._shown += self._batches.pop(0)
        return list(self._shown)


class States:
    """Answers `running` for the first `running_for` questions, then `final`."""

    def __init__(self, final: RunState | None, running_for: int = 0) -> None:
        self._final = final
        self._left = running_for
        self.error: Exception | None = None

    async def save(self, state: RunState) -> None:
        raise AssertionError("the stream only reads")

    async def get(self, run_id: str) -> RunState | None:
        if self.error is not None:
            raise self.error
        if self._left > 0:
            self._left -= 1
            return RunState(run_id=run_id, status=RunStatus.RUNNING)
        return self._final


SUCCEEDED = RunState(run_id=RUN_ID, status=RunStatus.SUCCEEDED, result="{}")
RUN_FAILED = RunState(run_id=RUN_ID, status=RunStatus.FAILED, error="The Worker hit an error.")
RUNNING = RunState(run_id=RUN_ID, status=RunStatus.RUNNING)


def _stream(log: ScriptedLog, states: States) -> tuple[list[dict[str, object]], list[float]]:
    """Everything the stream yields, as the JSON a browser gets, and the pauses it took."""
    pauses: list[float] = []

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)

    async def collect() -> list[BaseEvent]:
        stream = agui_stream(RUN_ID, log, states, poll_seconds=1.0, sleep=sleep)
        return [event async for event in stream if event is not None]

    events = asyncio.run(collect())
    return [json.loads(e.model_dump_json(by_alias=True, exclude_none=True)) for e in events], pauses


def _kinds(events: list[dict[str, object]]) -> list[object]:
    return [event["type"] for event in events]


def test_each_event_becomes_the_ag_ui_event_of_the_same_meaning() -> None:
    def sent(event: RunEvent) -> dict[str, object]:
        dumped: dict[str, object] = json.loads(
            to_agui(event).model_dump_json(by_alias=True, exclude_none=True)
        )
        return dumped

    trace = {"traceId": TRACE_ID}
    assert sent(STARTED) == {
        "type": "RUN_STARTED",
        "threadId": RUN_ID,
        "runId": RUN_ID,
        "timestamp": AT_MS,
        "metadata": trace,
    }
    assert sent(CRITIC_ON) == {
        "type": "STEP_STARTED",
        "stepName": "critic",
        "timestamp": AT_MS,
        "metadata": {"detail": "round 2", **trace},
    }
    assert sent(READER_OFF) == {
        "type": "STEP_FINISHED",
        "stepName": "reader",
        "timestamp": AT_MS,
        "metadata": trace,
    }
    assert sent(FINISHED)["type"] == "RUN_FINISHED"
    assert sent(_event(RunEventType.APPROVAL_REQUESTED)) == {
        "type": "CUSTOM",
        "name": "approval_requested",
        "value": RUN_ID,
        "timestamp": AT_MS,
        "metadata": trace,
    }
    assert sent(FAILED) == {
        "type": "RUN_ERROR",
        "message": "Could not reach the model: APITimeoutError",
        "code": "run_failed",
        "timestamp": AT_MS,
        "metadata": trace,
    }


def test_a_finished_run_is_replayed_from_its_first_event_and_the_stream_ends() -> None:
    log = ScriptedLog([STARTED, READER_ON, READER_OFF, FINISHED])

    events, pauses = _stream(log, States(SUCCEEDED))

    assert _kinds(events) == ["RUN_STARTED", "STEP_STARTED", "STEP_FINISHED", "RUN_FINISHED"]
    assert pauses == []


def test_events_of_a_run_that_is_going_on_arrive_as_they_are_recorded() -> None:
    log = ScriptedLog([STARTED], [READER_ON], [], [READER_OFF, FINISHED])

    # The state is looked at when events arrive: twice it says running, then succeeded.
    events, pauses = _stream(log, States(SUCCEEDED, running_for=2))

    assert _kinds(events) == ["RUN_STARTED", "STEP_STARTED", "STEP_FINISHED", "RUN_FINISHED"]
    assert pauses == [1.0, 1.0, 1.0]


@pytest.mark.parametrize(
    ("final", "ending"),
    [
        (SUCCEEDED, {"type": "RUN_FINISHED", "threadId": RUN_ID, "runId": RUN_ID}),
        (
            RUN_FAILED,
            {"type": "RUN_ERROR", "message": "The Worker hit an error.", "code": "run_failed"},
        ),
    ],
)
def test_a_run_that_ended_without_an_ending_in_its_log_gets_one_from_its_state(
    final: RunState, ending: dict[str, object]
) -> None:
    log = ScriptedLog([STARTED, READER_ON])

    events, _ = _stream(log, States(final))

    assert events[-1] == ending
    assert len(events) == 3


def test_an_ending_recorded_just_after_the_state_is_sent_once_and_not_made_up_again() -> None:
    # First read: no ending yet. The state says finished; the second look finds the ending.
    log = ScriptedLog([STARTED], [FINISHED])

    events, _ = _stream(log, States(SUCCEEDED))

    assert _kinds(events) == ["RUN_STARTED", "RUN_FINISHED"]


def test_a_run_that_is_delivered_again_goes_on_after_its_first_ending() -> None:
    log = ScriptedLog([STARTED, FAILED], [STARTED, READER_ON, READER_OFF, FINISHED])

    events, _ = _stream(log, States(SUCCEEDED, running_for=1))

    assert _kinds(events) == [
        "RUN_STARTED",
        "RUN_ERROR",
        "RUN_STARTED",
        "STEP_STARTED",
        "STEP_FINISHED",
        "RUN_FINISHED",
    ]


@pytest.mark.parametrize("broken", ["log", "states"])
def test_a_store_that_cannot_be_read_ends_the_stream_without_blaming_the_run(broken: str) -> None:
    log = ScriptedLog([STARTED])
    states = States(RUNNING)
    if broken == "log":
        log.error = RunEventError("Could not reach Dapr: ConnectError")
    else:
        states.error = RunStateError("Could not reach Dapr: ConnectError")

    events, _ = _stream(log, states)

    assert events[-1] == {
        "type": "CUSTOM",
        "name": "stream_error",
        "value": "The run's events cannot be read.",
    }
    assert "RUN_ERROR" not in _kinds(events)


def test_a_stream_with_nothing_new_for_a_long_time_is_closed() -> None:
    events, pauses = _stream(ScriptedLog([STARTED]), States(RUNNING))

    assert _kinds(events) == ["RUN_STARTED"]
    assert MAX_IDLE_SECONDS - 2.0 <= sum(pauses) <= MAX_IDLE_SECONDS


def test_a_run_that_is_already_over_with_an_empty_log_gets_its_ending_at_once() -> None:
    events, pauses = _stream(ScriptedLog(), States(RUN_FAILED))

    assert _kinds(events) == ["RUN_ERROR"]
    assert pauses == []


def test_a_quiet_stream_sends_a_keep_alive_comment_now_and_then() -> None:
    async def sleep(seconds: float) -> None:
        return None

    async def collect() -> list[str]:
        stream = agui_stream(
            RUN_ID, ScriptedLog([STARTED]), States(RUNNING), poll_seconds=1.0, sleep=sleep
        )
        lines = []
        async for line in sse_lines(stream):
            lines.append(line)
            if len(lines) == 3:
                await stream.aclose()
                break
        return lines

    first, *rest = asyncio.run(collect())

    assert first.startswith('data: {"type":"RUN_STARTED"')
    assert rest == [KEEP_ALIVE, KEEP_ALIVE]
    assert KEEP_ALIVE.startswith(":") and KEEP_ALIVE_SECONDS < 60


def test_a_stream_nobody_listens_to_any_more_stops_reading() -> None:
    reads = 0

    class CountingLog(ScriptedLog):
        async def read(self, run_id: str) -> list[RunEvent]:
            nonlocal reads
            reads += 1
            return await super().read(run_id)

    async def listen_briefly() -> list[object]:
        stream = agui_stream(
            RUN_ID, CountingLog([STARTED, READER_ON]), States(RUNNING), poll_seconds=0.001
        )
        seen: list[object] = [await anext(stream), await anext(stream)]
        await stream.aclose()  # what happens when the browser goes away
        await asyncio.sleep(0.02)
        return seen

    seen = asyncio.run(listen_briefly())

    assert len(seen) == 2
    assert reads == 1


class FakePublisher:
    async def publish(self, request: object) -> None:
        raise AssertionError("watching a run queues nothing")


class FakeStore(States):
    """A run state store for the app: one finished run."""


def _client(log: ScriptedLog, final: RunState | None = SUCCEEDED) -> TestClient:
    app = create_app(
        FakePublisher(),  # type: ignore[arg-type]
        FakeStore(final),
        events=log,
        settings=load_settings({"EVENTS_POLL_SECONDS": "0.01"}),
    )
    return TestClient(app)


def test_the_endpoint_streams_the_events_as_server_sent_events_in_ag_ui_format() -> None:
    client = _client(ScriptedLog([STARTED, READER_ON, READER_OFF, FINISHED]))

    response = client.get(f"/runs/{RUN_ID}/events")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    messages = [
        json.loads(part.removeprefix("data: ")) for part in response.text.strip().split("\n\n")
    ]
    assert _kinds(messages) == ["RUN_STARTED", "STEP_STARTED", "STEP_FINISHED", "RUN_FINISHED"]
    assert messages[1]["stepName"] == "reader"


def test_an_unknown_run_has_no_stream() -> None:
    response = _client(ScriptedLog(), final=None).get(f"/runs/{RUN_ID}/events")

    assert (response.status_code, response.json()) == (404, {"detail": "No such run."})


def test_something_that_is_not_a_run_id_is_refused() -> None:
    assert _client(ScriptedLog()).get("/runs/not-a-run-id/events").status_code == 422


def test_a_run_store_that_is_down_is_a_503_and_not_an_empty_stream() -> None:
    store = FakeStore(SUCCEEDED)
    store.error = RunStateError("state store unreachable")
    app = create_app(FakePublisher(), store, events=ScriptedLog())  # type: ignore[arg-type]

    assert TestClient(app).get(f"/runs/{RUN_ID}/events").status_code == 503
