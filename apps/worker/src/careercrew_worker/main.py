"""The Worker service: Dapr delivers each queued run to `POST /runs`. Start: `make worker`."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

import httpx
from fastapi import APIRouter, FastAPI, Request
from pydantic import BaseModel, ValidationError

from careercrew_agents import (
    CHECKPOINT_CONTRACTS,
    AgentPrompt,
    CheckpointStorage,
    Critic,
    CriticAgent,
    CriticPrompt,
    Exporter,
    Matcher,
    ModelInfo,
    Profiler,
    Reader,
    ReaderAgent,
    ReaderPrompt,
    ResumeCritic,
    ResumeExporter,
    ResumeMatcher,
    ResumeProfiler,
    ResumeTailor,
    Tailor,
    TailorAgent,
    TailorPrompt,
    in_memory_checkpoints,
    load_prompt,
)
from careercrew_contracts import ApprovalDecision, RunRequest, RunState, RunStatus
from careercrew_dapr import DaprFileStore, DaprRunEventLog, DaprRunStateStore
from careercrew_dapr.checkpoints import DaprCheckpointStorage
from careercrew_documentdb import resume_store_from_secret
from careercrew_models import OpenAIEmbedder, agent_chat_client, open_model_client
from careercrew_ports import (
    CheckpointStoreError,
    Coach,
    RunEventLog,
    RunStateError,
    RunStateStore,
    SafetyCheck,
)
from careercrew_telemetry import Telemetry, run_scope, setup_telemetry
from careercrew_worker.coach import A2ACoach
from careercrew_worker.documents import DoclingDocumentReader
from careercrew_worker.docx_writer import DocxResumeWriter
from careercrew_worker.processor import process_decision, process_run
from careercrew_worker.resume_tools import McpResumeTools
from careercrew_worker.safety import LlamaGuardSafetyCheck
from careercrew_worker.settings import Settings, load_settings

logger = logging.getLogger(__name__)
router = APIRouter()

RUNS_ROUTE = "/runs"
DECISIONS_ROUTE = "/decisions"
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


class _DecisionDelivery(BaseModel):
    """The same envelope around an owner's decision on a waiting run."""

    data: ApprovalDecision


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/dapr/subscribe")
async def subscriptions(request: Request) -> list[dict[str, str]]:
    """Dapr asks this once at start-up: which topics does the app want, and on which route?"""
    settings: Settings = request.app.state.settings
    return [
        {"pubsubname": settings.pubsub, "topic": settings.jobs_topic, "route": RUNS_ROUTE},
        {
            "pubsubname": settings.pubsub,
            "topic": settings.decisions_topic,
            "route": DECISIONS_ROUTE,
        },
    ]


@router.post(RUNS_ROUTE)
async def handle_run(request: Request) -> dict[str, str]:
    """Process one delivered run. Always 200; the body tells Dapr to ack, retry or drop."""
    try:
        delivery = _Delivery.model_validate_json(await request.body())
    except ValidationError as exc:
        logger.error("Dropping a message that is not a RunRequest (%d errors)", exc.error_count())
        return DROP
    state = request.app.state
    work = process_run(
        delivery.data, *_collaborators(state), **_surroundings(state, delivery.data.run_id)
    )
    return await _handle(delivery.data.run_id, work, state)


@router.post(DECISIONS_ROUTE)
async def handle_decision(request: Request) -> dict[str, str]:
    """Go on with a waiting run after its owner decided. Answers Dapr as `handle_run` does."""
    try:
        delivery = _DecisionDelivery.model_validate_json(await request.body())
    except ValidationError as exc:
        logger.error("Dropping a message that is not a decision (%d errors)", exc.error_count())
        return DROP
    state = request.app.state
    run_id = delivery.data.run_id
    work = process_decision(delivery.data, *_collaborators(state), **_surroundings(state, run_id))
    return await _handle(run_id, work, state)


def _collaborators(state: Any) -> tuple[Any, ...]:
    """What every run needs, in the order `process_run` and `process_decision` take it."""
    return (
        state.safety,
        state.reader,
        state.profiler,
        state.matcher,
        state.tailor,
        state.critic,
        state.coach,
        state.run_states,
    )


def _surroundings(state: Any, run_id: str) -> dict[str, Any]:
    telemetry: Telemetry = state.telemetry
    return {
        "checkpoints": state.checkpoints(run_id),
        "tracer": telemetry.tracer("careercrew_worker.workflow"),
        "events": state.events,
        "exporter": state.exporter,
    }


async def _handle(run_id: str, work: Awaitable[None], state: Any) -> dict[str, str]:
    """Do the work and tell Dapr what to do with the message: ack, deliver again or drop."""
    with run_scope(run_id):
        try:
            await work
        except RunStateError:
            logger.exception("Could not save run %s; asking Dapr to retry", run_id)
            return RETRY
        except CheckpointStoreError as exc:
            logger.error(
                "Could not reach the checkpoints of run %s; asking Dapr to retry: %s", run_id, exc
            )
            return RETRY
        except Exception as exc:
            # A bug, not an outage: retrying would fail the same way. Only the type is logged,
            # because the message of an unknown error may quote the posting.
            logger.error("Run %s hit an unexpected %s", run_id, type(exc).__name__)
            await _mark_failed(run_id, state.run_states)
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
            httpx.AsyncClient(timeout=settings.coach_timeout_seconds) as coach_http,
        ):
            telemetry.instrument_client(dapr)
            # Instrumented, so the Coach's spans join the run's trace. Nothing is sent until a
            # run reaches the Coach step.
            telemetry.instrument_client(coach_http)
            app.state.coach = A2ACoach(coach_http, settings.coach_url)
            app.state.run_states = DaprRunStateStore(dapr, settings.statestore)
            app.state.events = DaprRunEventLog(dapr, settings.statestore)
            app.state.exporter = ResumeExporter(
                DaprFileStore(dapr, settings.files), DocxResumeWriter()
            )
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
            tools = McpResumeTools(settings.mcp_url, timeout_seconds=settings.mcp_timeout_seconds)
            model_tracer = telemetry.tracer("careercrew_worker.model")
            app.state.matcher = ResumeMatcher(tools, settings.match_min_score)
            app.state.tailor = ResumeTailor(
                tools,
                TailorAgent(
                    agent_chat_client(models, settings.tailor_model),
                    _prompt("tailor", TailorPrompt),
                    _model_info(settings, settings.tailor_model, models.base_url.host),
                    reasoning_effort=settings.model_reasoning_effort,
                    tracer=model_tracer,
                ),
            )
            # No reasoning effort: the Critic's model was measured without it, and a model
            # that does not know the setting may refuse the call.
            app.state.critic = ResumeCritic(
                tools,
                CriticAgent(
                    agent_chat_client(models, settings.critic_model),
                    _prompt("critic", CriticPrompt),
                    _model_info(settings, settings.critic_model, models.base_url.host),
                    tracer=model_tracer,
                ),
            )
            yield
    finally:
        await asyncio.to_thread(telemetry.shutdown)


def _reader_prompt() -> ReaderPrompt:
    return _prompt("reader", ReaderPrompt)


def _prompt(name: str, kind: type[AgentPrompt]) -> AgentPrompt:
    """Version 1 of the agent's two prompt files: the task and the reminder."""
    return kind(
        system=load_prompt(name, version=1), reminder=load_prompt(f"{name}_reminder", version=1)
    )


def _model_info(settings: Settings, model: str, host: str) -> ModelInfo:
    return ModelInfo(name=model, provider=settings.model_provider, server_address=host)


def create_app(
    reader: Reader | None = None,
    safety: SafetyCheck | None = None,
    profiler: Profiler | None = None,
    matcher: Matcher | None = None,
    tailor: Tailor | None = None,
    critic: Critic | None = None,
    coach: Coach | None = None,
    run_states: RunStateStore | None = None,
    settings: Settings | None = None,
    telemetry: Telemetry | None = None,
    checkpoints: CheckpointsForRun | None = None,
    events: RunEventLog | None = None,
    exporter: Exporter | None = None,
) -> FastAPI:
    """Build the app. Pass all eight fakes in tests; otherwise the real adapters are used.

    `settings` default to the process environment. So does `telemetry` with the real adapters;
    with fakes it defaults to off. `checkpoints`, `events` and `exporter` are used with the
    fakes only:
    checkpoints default to ones kept in memory, which are gone when the run ends, without
    `events` nothing is recorded, and without an `exporter` no file is written.
    """
    title = "CareerCrew Worker"
    fakes = (reader, safety, profiler, matcher, tailor, critic, coach, run_states)
    if all(fake is None for fake in fakes):
        telemetry = telemetry or setup_telemetry(SERVICE_NAME)
        app = FastAPI(
            title=title, lifespan=_adapters_lifespan, telemetry=telemetry.fastapi_config()
        )
    elif any(fake is None for fake in fakes):
        raise ValueError(
            "Pass all of `reader`, `safety`, `profiler`, `matcher`, `tailor`, `critic`, `coach` "
            "and `run_states`, or none"
        )
    else:
        telemetry = telemetry or Telemetry.disabled()
        app = FastAPI(title=title, telemetry=telemetry.fastapi_config())
        app.state.reader = reader
        app.state.safety = safety
        app.state.profiler = profiler
        app.state.matcher = matcher
        app.state.tailor = tailor
        app.state.critic = critic
        app.state.coach = coach
        app.state.events = events
        app.state.exporter = exporter
        app.state.run_states = run_states
        app.state.checkpoints = checkpoints or (lambda _run_id: in_memory_checkpoints())
    app.state.telemetry = telemetry
    app.state.settings = settings or load_settings()
    app.include_router(router)
    return app
