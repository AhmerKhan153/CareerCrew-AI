"""The Worker service: Dapr delivers each queued run to `POST /runs`. Start: `make worker`."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, FastAPI, Request
from pydantic import BaseModel, ValidationError

from careercrew_agents import (
    CHECKPOINT_CONTRACTS,
    CheckpointStorage,
    in_memory_checkpoints,
    load_prompt,
)
from careercrew_contracts import RunRequest, RunState, RunStatus
from careercrew_dapr import DaprRunStateStore
from careercrew_dapr.checkpoints import DaprCheckpointStorage
from careercrew_ports import ChatModel, CheckpointStoreError, RunStateError, RunStateStore
from careercrew_telemetry import Telemetry, run_scope, setup_telemetry
from careercrew_worker.model import open_chat_model
from careercrew_worker.processor import SummaryPrompt, process_run
from careercrew_worker.settings import Settings, load_settings

logger = logging.getLogger(__name__)
router = APIRouter()

RUNS_ROUTE = "/runs"
SERVICE_NAME = "careercrew-worker"

# The packages whose INFO lines the Worker prints (a run resuming, a repeated delivery skipped).
_LOGGED_PACKAGES = ("careercrew_agents", "careercrew_dapr", "careercrew_worker")

# Gives a run its own checkpoint store, so one run can never resume from another's checkpoint.
CheckpointsForRun = Callable[[str], CheckpointStorage]

# How the app tells Dapr what to do with a delivered message.
SUCCESS = {"status": "SUCCESS"}
RETRY = {"status": "RETRY"}
DROP = {"status": "DROP"}


class _Delivery(BaseModel):
    """The CloudEvent envelope Dapr wraps around a published message; only `data` matters."""

    data: RunRequest


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/dapr/subscribe")
async def subscriptions(request: Request) -> list[dict[str, str]]:
    """Dapr asks this once at start-up: which topics does the app want, and on which route?"""
    settings: Settings = request.app.state.settings
    return [{"pubsubname": settings.pubsub, "topic": settings.jobs_topic, "route": RUNS_ROUTE}]


@router.post(RUNS_ROUTE)
async def handle_run(request: Request) -> dict[str, str]:
    """Process one delivered run. Always 200; the body tells Dapr to ack, retry or drop."""
    try:
        delivery = _Delivery.model_validate_json(await request.body())
    except ValidationError as exc:
        logger.error("Dropping a message that is not a RunRequest (%d errors)", exc.error_count())
        return DROP

    state = request.app.state
    telemetry: Telemetry = state.telemetry
    with run_scope(delivery.data.run_id):
        try:
            await process_run(
                delivery.data,
                state.model,
                state.run_states,
                state.prompt,
                state.checkpoints(delivery.data.run_id),
                telemetry.tracer("careercrew_worker.workflow"),
            )
        except RunStateError:
            logger.exception("Could not save run %s; asking Dapr to retry", delivery.data.run_id)
            return RETRY
        except CheckpointStoreError as exc:
            logger.error(
                "Could not reach the checkpoints of run %s; asking Dapr to retry: %s",
                delivery.data.run_id,
                exc,
            )
            return RETRY
        except Exception as exc:
            # A bug, not an outage: retrying would fail the same way. Only the type is logged,
            # because the message of an unknown error may quote the posting.
            logger.error("Run %s hit an unexpected %s", delivery.data.run_id, type(exc).__name__)
            await _mark_failed(delivery.data.run_id, state.run_states)
            return DROP
    return SUCCESS


async def _mark_failed(run_id: str, run_states: RunStateStore) -> None:
    """Best effort: do not leave a run that will never finish looking `running`."""
    failed = RunState(
        run_id=run_id, status=RunStatus.FAILED, error="The Worker hit an unexpected error."
    )
    try:
        await run_states.save(failed)
    except RunStateError:
        logger.exception("Could not mark run %s as failed", run_id)


def _show_info_logs() -> None:
    """Print the app's INFO lines next to uvicorn's own.

    Uvicorn sets up only its own loggers, so Python would drop everything below WARNING.
    Safe to call again: a logger that already has a handler is left alone.
    """
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
    for name in _LOGGED_PACKAGES:
        package_logger = logging.getLogger(name)
        if not package_logger.handlers:
            package_logger.addHandler(handler)
        package_logger.setLevel(logging.INFO)


@asynccontextmanager
async def _adapters_lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    telemetry: Telemetry = app.state.telemetry
    _show_info_logs()
    try:
        async with (
            httpx.AsyncClient(base_url=settings.dapr_base_url, timeout=10.0) as dapr,
            open_chat_model(
                base_url=settings.model_base_url,
                model=settings.model,
                timeout_seconds=settings.model_timeout_seconds,
                provider=settings.model_provider,
                tracer=telemetry.tracer("careercrew_worker.model"),
            ) as model,
        ):
            telemetry.instrument_client(dapr)
            app.state.run_states = DaprRunStateStore(dapr, settings.statestore)
            app.state.checkpoints = lambda run_id: DaprCheckpointStorage(
                dapr, settings.statestore, run_id, CHECKPOINT_CONTRACTS
            )
            app.state.model = model
            yield
    finally:
        await asyncio.to_thread(telemetry.shutdown)


def create_app(
    model: ChatModel | None = None,
    run_states: RunStateStore | None = None,
    settings: Settings | None = None,
    telemetry: Telemetry | None = None,
    checkpoints: CheckpointsForRun | None = None,
) -> FastAPI:
    """Build the app. Pass both fakes in tests; otherwise the real adapters are used.

    `settings` default to the process environment. So does `telemetry` with the real adapters;
    with fakes it defaults to off. `checkpoints` is used with the fakes only and defaults to
    checkpoints kept in memory, which are gone when the run ends.
    """
    title = "CareerCrew Worker"
    if model is None and run_states is None:
        telemetry = telemetry or setup_telemetry(SERVICE_NAME)
        app = FastAPI(
            title=title, lifespan=_adapters_lifespan, telemetry=telemetry.fastapi_config()
        )
    elif model is None or run_states is None:
        raise ValueError("Pass both `model` and `run_states`, or neither")
    else:
        telemetry = telemetry or Telemetry.disabled()
        app = FastAPI(title=title, telemetry=telemetry.fastapi_config())
        app.state.model = model
        app.state.run_states = run_states
        app.state.checkpoints = checkpoints or (lambda _run_id: in_memory_checkpoints())
    app.state.telemetry = telemetry
    app.state.settings = settings or load_settings()
    app.state.prompt = SummaryPrompt(
        system=load_prompt("placeholder_summary", version=1),
        reminder=load_prompt("placeholder_summary_reminder", version=1),
    )
    app.include_router(router)
    return app
