"""A run's events as an AG-UI stream: what `GET /runs/{run_id}/events` sends.

The Worker records plain `RunEvent`s; this module, the only one that knows AG-UI, turns each
into the AG-UI event of the same meaning and into the text that is sent. The stream first
replays what the log already holds, then looks for more every `poll_seconds` until the run
has ended.

`RunState` decides when a run has ended, not the log: an ending event can be missing (see the
`RunEventLog` port). When the state says the run is over and the log has no ending yet, one is
made up from the state, so a watcher always sees how the run ended.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from ag_ui.core import (
    BaseEvent,
    CustomEvent,
    EventType,
    RunErrorEvent,
    RunFinishedEvent,
    RunStartedEvent,
    StepFinishedEvent,
    StepStartedEvent,
)
from ag_ui.encoder import EventEncoder

from careercrew_contracts import RunEvent, RunEventType, RunState, RunStatus
from careercrew_ports import RunEventError, RunEventLog, RunStateError, RunStateStore

# How often the run's state is looked at while nothing new arrives, in polls.
STATE_CHECK_EVERY = 5
# A stream that has shown nothing new for this long is closed; the page can open another.
MAX_IDLE_SECONDS = 15 * 60.0

# A proxy cuts a connection on which nothing is sent; a model step can take minutes.
KEEP_ALIVE_SECONDS = 15.0
# A line that starts with a colon is a comment in server-sent events: the browser ignores it.
KEEP_ALIVE = ": keep-alive\n\n"
SSE_MEDIA_TYPE = "text/event-stream"

STREAM_ERROR = "stream_error"
APPROVAL_REQUESTED = "approval_requested"

_FINISHED = frozenset({RunStatus.SUCCEEDED, RunStatus.FAILED})
_ENDINGS = frozenset({RunEventType.RUN_FINISHED, RunEventType.RUN_ERROR})

Sleep = Callable[[float], Awaitable[None]]


def to_agui(event: RunEvent) -> BaseEvent:
    """The AG-UI event that says the same as `event`. One thread per run."""
    timestamp = int(event.at.timestamp() * 1000)
    metadata: dict[str, str] = {}
    if event.detail:
        metadata["detail"] = event.detail
    if event.trace_id:
        metadata["traceId"] = event.trace_id
    extra = {"timestamp": timestamp, "metadata": metadata or None}
    match event.type:
        case RunEventType.RUN_STARTED:
            return RunStartedEvent(
                type=EventType.RUN_STARTED, thread_id=event.run_id, run_id=event.run_id, **extra
            )
        case RunEventType.STEP_STARTED:
            return StepStartedEvent(
                type=EventType.STEP_STARTED, step_name=event.step or "", **extra
            )
        case RunEventType.STEP_FINISHED:
            return StepFinishedEvent(
                type=EventType.STEP_FINISHED, step_name=event.step or "", **extra
            )
        case RunEventType.RUN_FINISHED:
            return RunFinishedEvent(
                type=EventType.RUN_FINISHED, thread_id=event.run_id, run_id=event.run_id, **extra
            )
        case RunEventType.APPROVAL_REQUESTED:
            # AG-UI has no event of its own for "the run waits for a person": a named custom one.
            return CustomEvent(
                type=EventType.CUSTOM, name=APPROVAL_REQUESTED, value=event.run_id, **extra
            )
        case RunEventType.RUN_ERROR:
            return RunErrorEvent(
                type=EventType.RUN_ERROR,
                message=event.detail or "The run failed.",
                code="run_failed",
                timestamp=timestamp,
                metadata={"traceId": event.trace_id} if event.trace_id else None,
            )


async def agui_stream(
    run_id: str,
    log: RunEventLog,
    run_states: RunStateStore,
    *,
    poll_seconds: float,
    sleep: Sleep = asyncio.sleep,
) -> AsyncIterator[BaseEvent | None]:
    """Yield the run's events as AG-UI events until the run has ended.

    `None` stands for "nothing new for `KEEP_ALIVE_SECONDS`". A log or a state store that
    cannot be read ends the stream with a `stream_error` custom event: the stream broke, which
    says nothing about the run.
    """
    sent = 0
    ended = False
    idle_polls = 0
    first = True
    try:
        while True:
            fresh = (await log.read(run_id))[sent:]
            for event in fresh:
                yield to_agui(event)
                ended = event.type in _ENDINGS
            sent += len(fresh)
            idle_polls = 0 if fresh else idle_polls + 1
            # At once for a run that is already over; then whenever something arrives, and
            # now and then while nothing does.
            if first or ended or idle_polls % STATE_CHECK_EVERY == 0:
                first = False
                state = await run_states.get(run_id)
                if state is not None and state.status in _FINISHED:
                    # The state is saved before the ending is logged: look once more.
                    late = (await log.read(run_id))[sent:]
                    for event in late:
                        yield to_agui(event)
                        ended = event.type in _ENDINGS
                    if not ended:
                        yield _ending_from(state)
                    return
            if idle_polls * poll_seconds >= MAX_IDLE_SECONDS:
                return
            if idle_polls and idle_polls * poll_seconds % KEEP_ALIVE_SECONDS < poll_seconds:
                yield None  # nothing new for a while: the caller sends a keep-alive
            await sleep(poll_seconds)
    except (RunEventError, RunStateError):
        yield CustomEvent(
            type=EventType.CUSTOM, name=STREAM_ERROR, value="The run's events cannot be read."
        )


def _ending_from(state: RunState) -> BaseEvent:
    if state.status is RunStatus.SUCCEEDED:
        return RunFinishedEvent(
            type=EventType.RUN_FINISHED, thread_id=state.run_id, run_id=state.run_id
        )
    return RunErrorEvent(
        type=EventType.RUN_ERROR,
        message=(state.error or "The run failed.")[:120],
        code="run_failed",
    )


async def sse_lines(events: AsyncIterator[BaseEvent | None]) -> AsyncIterator[str]:
    """Each event as one server-sent message, and a comment line where nothing happened."""
    encoder = EventEncoder()
    async for event in events:
        yield KEEP_ALIVE if event is None else encoder.encode(event)
