"""The Worker service: Dapr delivers each queued run to `POST /runs`. Start: `make worker`."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import APIRouter, FastAPI, Request
from pydantic import BaseModel, ValidationError

from careercrew_agents import (
    CHECKPOINT_CONTRACTS,
    CheckpointStorage,
    Matcher,
    ModelInfo,
    Profiler,
    Reader,
    ReaderAgent,
    ReaderPrompt,
    ResumeMatcher,
    ResumeProfiler,
    in_memory_checkpoints,
    load_prompt,
)
from careercrew_contracts import RunRequest, RunState, RunStatus
from careercrew_dapr import DaprFileStore, DaprRunStateStore
from careercrew_dapr.checkpoints import DaprCheckpointStorage
from careercrew_documentdb import resume_store_from_secret
from careercrew_models import OpenAIEmbedder, open_model_client
from careercrew_ports import (
    CheckpointStoreError,
    RunStateError,
    RunStateStore,
    SafetyCheck,
)
from careercrew_telemetry import Telemetry, run_scope, setup_telemetry
from careercrew_worker.documents import DoclingDocumentReader
from careercrew_worker.model import agent_chat_client
from careercrew_worker.processor import process_run
from careercrew_worker.resume_tools import McpResumeTools
from careercrew_worker.safety import LlamaGuardSafetyCheck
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
                state.safety,
                state.reader,
                state.profiler,
                state.matcher,
                state.run_states,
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
            open_model_client(
                base_url=settings.model_base_url, timeout_seconds=settings.model_timeout_seconds
            ) as models,
            AsyncExitStack() as connections,
        ):
            telemetry.instrument_client(dapr)
            app.state.run_states = DaprRunStateStore(dapr, settings.statestore)
            app.state.checkpoints = lambda run_id: DaprCheckpointStorage(
                dapr, settings.statestore, run_id, CHECKPOINT_CONTRACTS
            )
            app.state.safety = LlamaGuardSafetyCheck(models, settings.safety_model)
            app.state.reader = ReaderAgent(
                agent_chat_client(models, settings.model),
                _reader_prompt(),
                ModelInfo(
                    name=settings.model,
                    provider=settings.model_provider,
                    server_address=models.base_url.host,
                ),
                reasoning_effort=settings.model_reasoning_effort,
                tracer=telemetry.tracer("careercrew_worker.model"),
            )
            app.state.profiler = ResumeProfiler(
                DaprFileStore(dapr, settings.files),
                DoclingDocumentReader(),
                OpenAIEmbedder(
                    models,
                    settings.embedding_model,
                    settings.model_provider,
                    telemetry.tracer("careercrew_worker.model"),
                ),
                resume_store_from_secret(
                    dapr,
                    secret_store=settings.secrets,
                    secret_name=settings.documentdb_uri_secret,
                    database_name=settings.documentdb_database,
                    connections=connections,
                ),
            )
            # Nothing connects to the MCP server until a run reaches the Match step.
            app.state.matcher = ResumeMatcher(
                McpResumeTools(settings.mcp_url, timeout_seconds=settings.mcp_timeout_seconds),
                settings.match_min_score,
            )
            yield
    finally:
        await asyncio.to_thread(telemetry.shutdown)


def _reader_prompt() -> ReaderPrompt:
    return ReaderPrompt(
        system=load_prompt("reader", version=1),
        reminder=load_prompt("reader_reminder", version=1),
    )


def create_app(
    reader: Reader | None = None,
    safety: SafetyCheck | None = None,
    profiler: Profiler | None = None,
    matcher: Matcher | None = None,
    run_states: RunStateStore | None = None,
    settings: Settings | None = None,
    telemetry: Telemetry | None = None,
    checkpoints: CheckpointsForRun | None = None,
) -> FastAPI:
    """Build the app. Pass all five fakes in tests; otherwise the real adapters are used.

    `settings` default to the process environment. So does `telemetry` with the real adapters;
    with fakes it defaults to off. `checkpoints` is used with the fakes only and defaults to
    checkpoints kept in memory, which are gone when the run ends.
    """
    title = "CareerCrew Worker"
    fakes = (reader, safety, profiler, matcher, run_states)
    if all(fake is None for fake in fakes):
        telemetry = telemetry or setup_telemetry(SERVICE_NAME)
        app = FastAPI(
            title=title, lifespan=_adapters_lifespan, telemetry=telemetry.fastapi_config()
        )
    elif any(fake is None for fake in fakes):
        raise ValueError(
            "Pass all of `reader`, `safety`, `profiler`, `matcher` and `run_states`, or none"
        )
    else:
        telemetry = telemetry or Telemetry.disabled()
        app = FastAPI(title=title, telemetry=telemetry.fastapi_config())
        app.state.reader = reader
        app.state.safety = safety
        app.state.profiler = profiler
        app.state.matcher = matcher
        app.state.run_states = run_states
        app.state.checkpoints = checkpoints or (lambda _run_id: in_memory_checkpoints())
    app.state.telemetry = telemetry
    app.state.settings = settings or load_settings()
    app.include_router(router)
    return app
