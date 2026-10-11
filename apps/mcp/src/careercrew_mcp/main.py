"""The MCP server as a web app: tools at `POST /mcp`. Start: `make mcp`."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from careercrew_documentdb import resume_store_from_secret
from careercrew_mcp.lookup import ResumeLookup
from careercrew_mcp.server import MCP_PATH, OpenLookup, build_server
from careercrew_mcp.settings import Settings, load_settings
from careercrew_models import OpenAIEmbedder, open_model_client
from careercrew_telemetry import Telemetry, setup_telemetry

SERVICE_NAME = "careercrew-mcp"

# The names this machine has for itself. The server has no sign-in yet, so by default it
# answers nobody else.
_LOOPBACK = ("127.0.0.1", "localhost", "[::1]")


def create_app(
    lookup: ResumeLookup | None = None,
    settings: Settings | None = None,
    telemetry: Telemetry | None = None,
) -> Starlette:
    """Build the app. Pass a `lookup` over fakes in tests; otherwise the real adapters are used.

    `settings` default to the process environment. So does `telemetry`, which only the real
    adapters use: a `lookup` passed in already has its tracer.
    """
    settings = settings or load_settings()
    if lookup is None:
        open_lookup = _adapters(settings, telemetry or setup_telemetry(SERVICE_NAME))
    else:
        open_lookup = _fixed(lookup)
    server = build_server(open_lookup)

    @server.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    # Every tool call stands alone, so no session is kept and a call is answered with plain
    # JSON: any instance of the server can answer any call.
    return server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        json_response=True,
        stateless_http=True,
        transport_security=_transport_security(settings.allowed_hosts),
    )


def _transport_security(extra_hosts: tuple[str, ...]) -> TransportSecuritySettings:
    """Refuse a request whose `Host` is not one of ours, or that a page on another site made.

    A web page can make the browser call a server on the user's machine under a name the
    page controls (DNS rebinding); the `Host` header gives it away. Passed explicitly because
    the SDK turns this check off, without saying so, for any host that is not a loopback name.
    """
    hosts = [*_LOOPBACK, *extra_hosts]
    origins = [f"http://{host}" for host in _LOOPBACK] + [f"https://{host}" for host in extra_hosts]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[*hosts, *(f"{host}:*" for host in hosts)],
        allowed_origins=[*origins, *(f"{origin}:*" for origin in origins)],
    )


def _fixed(lookup: ResumeLookup) -> OpenLookup:
    @asynccontextmanager
    async def open_lookup() -> AsyncIterator[ResumeLookup]:
        yield lookup

    return open_lookup


def _adapters(settings: Settings, telemetry: Telemetry) -> OpenLookup:
    @asynccontextmanager
    async def open_lookup() -> AsyncIterator[ResumeLookup]:
        tracer = telemetry.tracer("careercrew_mcp.tools")
        try:
            async with (
                httpx.AsyncClient(base_url=settings.dapr_base_url, timeout=10.0) as dapr,
                open_model_client(
                    base_url=settings.model_base_url,
                    timeout_seconds=settings.model_timeout_seconds,
                ) as models,
                AsyncExitStack() as connections,
            ):
                telemetry.instrument_client(dapr)
                yield ResumeLookup(
                    OpenAIEmbedder(
                        models, settings.embedding_model, settings.model_provider, tracer
                    ),
                    resume_store_from_secret(
                        dapr,
                        secret_store=settings.secrets,
                        secret_name=settings.documentdb_uri_secret,
                        database_name=settings.documentdb_database,
                        connections=connections,
                    ),
                    tracer,
                )
        finally:
            await asyncio.to_thread(telemetry.shutdown)

    return open_lookup
