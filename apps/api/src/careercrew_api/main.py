"""The API service: `GET /health`, `POST /runs`, `GET /runs/{run_id}`, its `/events` stream and
`POST /runs/{run_id}/decision`.

Start: `make api`.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Request, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from careercrew_api.events import SSE_MEDIA_TYPE, agui_stream, sse_lines
from careercrew_api.limits import BodySizeLimit
from careercrew_api.publisher import DaprJobPublisher
from careercrew_api.schemas import MAX_BODY_BYTES, DecisionSubmission, RunSubmission
from careercrew_api.settings import Settings, load_settings
from careercrew_contracts import (
    ApprovalDecision,
    ApprovalRequest,
    RunAccepted,
    RunEvent,
    RunRequest,
    RunState,
    RunStatus,
)
from careercrew_dapr import DaprRunEventLog, DaprRunStateStore
from careercrew_ports import (
    JobPublisher,
    JobPublishError,
    RunEventLog,
    RunStateError,
    RunStateStore,
)
from careercrew_telemetry import Telemetry, run_scope, setup_telemetry

logger = logging.getLogger(__name__)
router = APIRouter()

SERVICE_NAME = "careercrew-api"

# Run IDs are minted by the server as 32 lower-case hex characters; nothing else can exist.
RunId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def get_publisher(request: Request) -> JobPublisher:
    publisher: JobPublisher = request.app.state.publisher
    return publisher


def get_run_states(request: Request) -> RunStateStore:
    run_states: RunStateStore = request.app.state.run_states
    return run_states


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def create_run(
    body: RunSubmission,
    publisher: Annotated[JobPublisher, Depends(get_publisher)],
    run_states: Annotated[RunStateStore, Depends(get_run_states)],
) -> RunAccepted:
    """Queue a tailoring run and return its ID straight away; the Worker does the work later."""
    run = RunRequest(resume_file=body.resume_file, job_posting=body.job_posting)
    with run_scope(run.run_id):
        try:
            # Saved before publishing, so this can never overwrite the Worker's later states.
            await run_states.save(RunState(run_id=run.run_id, status=RunStatus.QUEUED))
            await publisher.publish(run)
        except RunStateError as exc:
            logger.exception("Could not save run %s", run.run_id)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "The run store is unavailable; try again."
            ) from exc
        except JobPublishError as exc:
            logger.exception("Could not queue run %s", run.run_id)
            await _mark_not_queued(run.run_id, run_states)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "The job queue is unavailable; try again."
            ) from exc
    return RunAccepted(run_id=run.run_id, status=RunStatus.QUEUED)


@router.get("/runs/{run_id}")
async def get_run(
    run_id: RunId, run_states: Annotated[RunStateStore, Depends(get_run_states)]
) -> RunState:
    """Return what is known about a run: its status and, once finished, the result or error."""
    with run_scope(run_id):
        try:
            state = await run_states.get(run_id)
        except RunStateError as exc:
            logger.exception("Could not read run %s", run_id)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "The run store is unavailable; try again."
            ) from exc
    if state is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such run.")
    return state


@router.post("/runs/{run_id}/decision", status_code=status.HTTP_202_ACCEPTED)
async def decide(
    run_id: RunId,
    body: DecisionSubmission,
    publisher: Annotated[JobPublisher, Depends(get_publisher)],
    run_states: Annotated[RunStateStore, Depends(get_run_states)],
) -> RunAccepted:
    """Take the owner's decision on a waiting run and queue it; the Worker then goes on.

    Every proposed change that is not named in `rejected_lines` is accepted.
    """
    with run_scope(run_id):
        try:
            waiting = await run_states.get(run_id)
        except RunStateError as exc:
            raise _store_unavailable() from exc
        if waiting is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such run.")
        asked = _approval_request(waiting)
        proposed = {change.n for change in asked.changes}
        if not set(body.rejected_lines) <= proposed:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "A rejected line is not among the proposed changes.",
            )
        decision = ApprovalDecision(run_id=run_id, rejected_lines=sorted(set(body.rejected_lines)))
        try:
            # Saved before publishing: a second decision on the same run then finds it running.
            await run_states.save(RunState(run_id=run_id, status=RunStatus.RUNNING))
            await publisher.publish_decision(decision)
        except RunStateError as exc:
            raise _store_unavailable() from exc
        except JobPublishError as exc:
            logger.exception("Could not queue the decision on run %s", run_id)
            await _restore(waiting, run_states)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "The job queue is unavailable; try again."
            ) from exc
    return RunAccepted(run_id=run_id, status=RunStatus.RUNNING)


def _approval_request(state: RunState) -> ApprovalRequest:
    """What the run waits on; 409 when it is not waiting for a decision."""
    if state.status is RunStatus.WAITING_FOR_APPROVAL and state.result is not None:
        try:
            return ApprovalRequest.model_validate_json(state.result)
        except ValidationError:
            pass
    raise HTTPException(status.HTTP_409_CONFLICT, "The run is not waiting for a decision.")


def _store_unavailable() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, "The run store is unavailable; try again."
    )


async def _restore(waiting: RunState, run_states: RunStateStore) -> None:
    """Best effort: a decision that never reached the queue leaves the run waiting, as it was."""
    try:
        await run_states.save(waiting)
    except RunStateError:
        logger.exception("Could not put run %s back to waiting", waiting.run_id)


@router.get("/runs/{run_id}/events")
async def stream_run_events(run_id: RunId, request: Request) -> StreamingResponse:
    """Stream what happens in a run as AG-UI events over SSE, from its start until it ends.

    Server-sent events: one HTTP response that stays open while the server writes one small
    message after another. A page that connects late gets the earlier events first.
    """
    watching: _Watching = request.app.state.watching
    try:
        known = await watching.run_states.get(run_id) is not None
    except RunStateError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The run store is unavailable; try again."
        ) from exc
    if not known:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such run.")
    stream = agui_stream(
        run_id, watching.events, watching.run_states, poll_seconds=watching.poll_seconds
    )
    return StreamingResponse(
        sse_lines(stream),
        media_type=SSE_MEDIA_TYPE,
        # Proxies must pass each event on at once instead of collecting them.
        headers={"cache-control": "no-cache", "x-accel-buffering": "no"},
    )


@dataclass(frozen=True)
class _Watching:
    """What the event stream reads from, and how often."""

    events: RunEventLog
    run_states: RunStateStore
    poll_seconds: float


class _NoEvents:
    """The log of an app that was built without one: every run has no events."""

    async def append(self, event: RunEvent) -> None:
        return None

    async def read(self, run_id: str) -> list[RunEvent]:
        return []


async def _mark_not_queued(run_id: str, run_states: RunStateStore) -> None:
    """Best effort: do not leave a run that never reached the queue looking `queued`."""
    failed = RunState(run_id=run_id, status=RunStatus.FAILED, error="The run could not be queued.")
    try:
        await run_states.save(failed)
    except RunStateError:
        logger.exception("Could not mark run %s as failed", run_id)


@asynccontextmanager
async def _dapr_lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    telemetry: Telemetry = app.state.telemetry
    try:
        async with (
            httpx.AsyncClient(base_url=settings.dapr_base_url, timeout=10.0) as client,
            httpx.AsyncClient(base_url=settings.dapr_base_url, timeout=10.0) as polling,
        ):
            telemetry.instrument_client(client)
            app.state.publisher = DaprJobPublisher(
                client, settings.pubsub, settings.jobs_topic, settings.decisions_topic
            )
            app.state.run_states = DaprRunStateStore(client, settings.statestore)
            # Not instrumented: a stream reads once a second for minutes, and a span for each
            # read would bury the runs in the dashboard.
            app.state.watching = _Watching(
                DaprRunEventLog(polling, settings.statestore),
                DaprRunStateStore(polling, settings.statestore),
                settings.events_poll_seconds,
            )
            yield
    finally:
        await asyncio.to_thread(telemetry.shutdown)


def create_app(
    publisher: JobPublisher | None = None,
    run_states: RunStateStore | None = None,
    telemetry: Telemetry | None = None,
    events: RunEventLog | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    """Build the app. Pass both fakes in tests; otherwise the Dapr adapters are used.

    `telemetry` defaults to the process environment with the Dapr adapters, and to off with
    fakes. `events` and `settings` are used with the fakes only: without `events` no run has
    any, and `settings` give the stream's poll interval.
    """
    title = "CareerCrew API"
    if publisher is None and run_states is None:
        telemetry = telemetry or setup_telemetry(SERVICE_NAME)
        app = FastAPI(title=title, lifespan=_dapr_lifespan, telemetry=telemetry.fastapi_config())
    elif publisher is None or run_states is None:
        raise ValueError("Pass both `publisher` and `run_states`, or neither")
    else:
        telemetry = telemetry or Telemetry.disabled()
        app = FastAPI(title=title, telemetry=telemetry.fastapi_config())
        app.state.publisher = publisher
        app.state.run_states = run_states
        app.state.watching = _Watching(
            events or _NoEvents(), run_states, (settings or load_settings({})).events_poll_seconds
        )
    app.state.telemetry = telemetry
    app.add_middleware(BodySizeLimit, max_bytes=MAX_BODY_BYTES)
    app.include_router(router)
    return app
