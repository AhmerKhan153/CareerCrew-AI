"""The Interview Coach as a web app: its Agent Card and its A2A endpoint. Start: `make coach`."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import (
    add_a2a_routes_to_fastapi,
    create_agent_card_routes,
    create_jsonrpc_routes,
)
from a2a.server.tasks import InMemoryTaskStore
from fastapi import FastAPI

from careercrew_agents import CoachAgent, CoachPrompt, InterviewCoach, ModelInfo, load_prompt
from careercrew_coach.card import RPC_PATH, build_card
from careercrew_coach.executor import CoachExecutor
from careercrew_coach.settings import Settings, load_settings
from careercrew_contracts import CoachRequest, InterviewQuestions
from careercrew_models import agent_chat_client, open_model_client
from careercrew_ports import Coach
from careercrew_telemetry import Telemetry, setup_telemetry

SERVICE_NAME = "careercrew-coach"


class _LateCoach:
    """The `Coach` the app answers with, set when the app starts and its model client is open."""

    def __init__(self) -> None:
        self.coach: Coach | None = None

    async def questions(self, request: CoachRequest) -> InterviewQuestions:
        if self.coach is None:
            raise RuntimeError("The Coach is asked before the app has started")
        return await self.coach.questions(request)


def create_app(
    coach: Coach | None = None,
    settings: Settings | None = None,
    telemetry: Telemetry | None = None,
) -> FastAPI:
    """Build the app. Pass a fake `coach` in tests; otherwise the real agent is used.

    `settings` default to the process environment. So does `telemetry` with the real agent;
    with a fake it defaults to off.
    """
    settings = settings or load_settings()
    late = _LateCoach()
    if coach is None:
        telemetry = telemetry or setup_telemetry(SERVICE_NAME)
        lifespan = _agent_lifespan(settings, telemetry, late)
    else:
        telemetry = telemetry or Telemetry.disabled()
        late.coach = coach
        lifespan = None
    app = FastAPI(
        title="CareerCrew Interview Coach", lifespan=lifespan, telemetry=telemetry.fastapi_config()
    )
    card = build_card(settings.public_url)
    handler = DefaultRequestHandler(
        agent_executor=CoachExecutor(late, telemetry.tracer("careercrew_coach.executor")),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(card),
        jsonrpc_routes=create_jsonrpc_routes(handler, RPC_PATH),
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def _agent_lifespan(
    settings: Settings, telemetry: Telemetry, late: _LateCoach
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            async with open_model_client(
                base_url=settings.model_base_url, timeout_seconds=settings.model_timeout_seconds
            ) as models:
                late.coach = InterviewCoach(
                    CoachAgent(
                        agent_chat_client(models, settings.model),
                        CoachPrompt(
                            system=load_prompt("coach", version=1),
                            reminder=load_prompt("coach_reminder", version=1),
                        ),
                        ModelInfo(
                            name=settings.model,
                            provider=settings.model_provider,
                            server_address=models.base_url.host,
                        ),
                        reasoning_effort=settings.model_reasoning_effort,
                        tracer=telemetry.tracer("careercrew_coach.model"),
                    )
                )
                yield
        finally:
            late.coach = None
            await asyncio.to_thread(telemetry.shutdown)

    return lifespan
