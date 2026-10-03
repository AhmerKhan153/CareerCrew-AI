"""The API service: `GET /health` and `POST /runs`. Start it with `make api`."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, status

from careercrew_api.limits import BodySizeLimit
from careercrew_api.publisher import DaprJobPublisher
from careercrew_api.schemas import MAX_BODY_BYTES, RunSubmission
from careercrew_api.settings import load_settings
from careercrew_contracts import RunAccepted, RunRequest, RunStatus
from careercrew_ports import JobPublisher, JobPublishError

logger = logging.getLogger(__name__)
router = APIRouter()


def get_publisher(request: Request) -> JobPublisher:
    publisher: JobPublisher = request.app.state.publisher
    return publisher


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def create_run(
    body: RunSubmission, publisher: Annotated[JobPublisher, Depends(get_publisher)]
) -> RunAccepted:
    """Queue a tailoring run and return its ID straight away; the Worker does the work later."""
    run = RunRequest(resume_file=body.resume_file, job_posting=body.job_posting)
    try:
        await publisher.publish(run)
    except JobPublishError as exc:
        logger.exception("Could not queue run %s", run.run_id)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The job queue is unavailable; try again."
        ) from exc
    return RunAccepted(run_id=run.run_id, status=RunStatus.QUEUED)


@asynccontextmanager
async def _dapr_lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    async with httpx.AsyncClient(base_url=settings.dapr_base_url, timeout=10.0) as client:
        app.state.publisher = DaprJobPublisher(client, settings.pubsub, settings.jobs_topic)
        yield


def create_app(publisher: JobPublisher | None = None) -> FastAPI:
    """Build the app. Pass a `publisher` in tests; otherwise the Dapr adapter is used."""
    if publisher is None:
        app = FastAPI(title="CareerCrew API", lifespan=_dapr_lifespan)
    else:
        app = FastAPI(title="CareerCrew API")
        app.state.publisher = publisher
    app.add_middleware(BodySizeLimit, max_bytes=MAX_BODY_BYTES)
    app.include_router(router)
    return app
