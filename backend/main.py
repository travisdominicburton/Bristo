"""FastAPI app: routes, CORS, and error responses."""

import asyncio
import logging
import math
import shutil
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from limits import parse_many
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

import config
from models import (
    ErrorDetail, ErrorResponse, JobCreated, JobProgress, JobRequest, Metadata, RebuildSummary,
)
from services import downloader, rebuilds as rebuilding
from services.downloader import ConverterError
from services.jobs import TERMINAL, Job, JobStore
from services.rebuilds import RebuildJob

logger = logging.getLogger(__name__)

MEDIA_TYPES = {"mp3": "audio/mpeg", "mp4": "video/mp4", "zip": "application/zip"}

PROGRESS_INTERVAL_SECONDS = 0.25
KEEPALIVE_SECONDS = 15
CLEANUP_INTERVAL_SECONDS = 60

# Anything not listed is a problem with the video or the link: 422.
ERROR_STATUS = {
    "unavailable": 404,
    "job_not_found": 404,
    "not_ready": 409,
    "too_large": 413,
    "failed": 500,
    "check_failed": 500,
    "not_installed": 501,
    "ffmpeg": 500,
    "network": 502,
    "blocked": 503,
}

jobs = JobStore(config.MAX_CONCURRENT_JOBS)
rebuilds = rebuilding.create_store()

# slowapi only logs a limit it can't read and then allows everything, so check them here.
for rate in (config.JOB_RATE_LIMIT, config.METADATA_RATE_LIMIT):
    parse_many(rate)
limiter = Limiter(key_func=get_remote_address)


async def clean_up_regularly() -> None:
    while True:
        try:
            await asyncio.to_thread(jobs.clean_up)
            await asyncio.to_thread(rebuilds.clean_up)
        except Exception:
            logger.exception("Cleanup failed; trying again later")
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    cleanup = asyncio.create_task(clean_up_regularly())
    yield
    cleanup.cancel()
    await asyncio.to_thread(jobs.shutdown)
    await asyncio.to_thread(rebuilds.shutdown)


app = FastAPI(title="YT2MP3", lifespan=lifespan, responses={422: {"model": ErrorResponse}})
app.state.limiter = limiter
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


def error_response(status: int, code: str, message: str) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status)


@app.exception_handler(ConverterError)
async def handle_converter_error(_: Request, exc: ConverterError) -> JSONResponse:
    return error_response(ERROR_STATUS.get(exc.code, 422), exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = ", ".join(sorted({str(e["loc"][-1]) for e in exc.errors()}))
    return error_response(422, "invalid_request", f"Missing or invalid: {fields}.")


@app.exception_handler(RateLimitExceeded)
async def handle_rate_limit(request: Request, _: RateLimitExceeded) -> JSONResponse:
    limit, keys = request.state.view_rate_limit
    reset_time = limiter.limiter.get_window_stats(limit, *keys).reset_time
    wait = max(1, math.ceil(reset_time - time.time()))
    unit = "second" if wait == 1 else "seconds"
    response = error_response(
        429, "rate_limited", f"Too many requests. Try again in {wait} {unit}."
    )
    response.headers["Retry-After"] = str(wait)
    return response


# Plain functions, not async, so FastAPI runs their blocking work in a thread.


@app.get("/api/metadata", response_model=Metadata)
@limiter.limit(lambda: config.METADATA_RATE_LIMIT)
def get_metadata(request: Request, url: Annotated[str, Query(max_length=2048)]) -> dict:
    return downloader.get_metadata(url)


@app.post("/api/jobs", status_code=202)
@limiter.limit(lambda: config.JOB_RATE_LIMIT)
def create_job(request: Request, body: JobRequest) -> JobCreated:
    return JobCreated(job_id=jobs.create(body.url, body.format, body.quality).id)


def progress_event(job: Job) -> str:
    progress = job.progress
    error = job.error if progress.status == "error" else None
    event = JobProgress(
        status=progress.status,
        percent=progress.percent,
        speed=progress.speed,
        eta=progress.eta,
        error=ErrorDetail(code=error.code, message=error.message) if error else None,
    )
    return f"data: {event.model_dump_json()}\n\n"


async def progress_stream(job: Job) -> AsyncIterator[str]:
    """Send the current state, then every change, until the job ends or is deleted."""
    last = ""
    idle = 0.0
    while not job.cancelled:
        # Read the status before building the event, so a finished job always sends "done".
        finished = job.status in TERMINAL
        event = progress_event(job)
        if event != last:
            last, idle = event, 0.0
            yield event
        elif idle >= KEEPALIVE_SECONDS:
            idle = 0.0
            yield ": keepalive\n\n"
        if finished:
            return
        await asyncio.sleep(PROGRESS_INTERVAL_SECONDS)
        idle += PROGRESS_INTERVAL_SECONDS


@app.get("/api/jobs/{job_id}/progress", response_class=StreamingResponse)
async def get_progress(job_id: str) -> StreamingResponse:
    return progress_response(jobs.get(job_id))


def progress_response(job: Job) -> StreamingResponse:
    return StreamingResponse(
        progress_stream(job),
        media_type="text/event-stream",
        # X-Accel-Buffering stops nginx from holding events back.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# HEAD lets the page check that a file still exists before it starts the download.
@app.head("/api/jobs/{job_id}/file", include_in_schema=False)
@app.get("/api/jobs/{job_id}/file", response_class=FileResponse)
def get_file(job_id: str) -> FileResponse:
    return file_response(jobs.get(job_id))


def file_response(job: Job) -> FileResponse:
    if job.status != "done":
        raise ConverterError("not_ready", "This file isn't ready to download.")
    if not job.result.path.is_file():
        raise ConverterError("job_not_found", "This file no longer exists.")
    return FileResponse(
        job.result.path, media_type=MEDIA_TYPES[job.format], filename=job.result.filename
    )


@app.delete("/api/jobs/{job_id}", status_code=204)
def delete_job(job_id: str) -> None:
    jobs.delete(job_id)


# --- Rebuild a beat ---


@app.post("/api/rebuilds", status_code=202)
@limiter.limit(lambda: config.JOB_RATE_LIMIT)
async def create_rebuild(
    request: Request,
    name: Annotated[str, Query(max_length=300)],
    owned: bool,
    bpm: Annotated[float | None, Query(ge=40, le=240)] = None,
) -> JobCreated:
    """The request body is the audio file itself, so it can be cut off when it gets too big."""
    if not owned:
        raise ConverterError("not_owned", "Confirm that you own this instrumental first.")
    title = name.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0].strip()
    job = RebuildJob(title=title or "Instrumental", bpm=bpm)
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    job.directory.mkdir(parents=True)
    try:
        received = 0
        with job.source.open("wb") as file:
            async for chunk in request.stream():
                received += len(chunk)
                if received > limit:
                    raise ConverterError(
                        "too_large", f"This file is larger than {config.MAX_UPLOAD_MB} MB."
                    )
                file.write(chunk)
        if not received:
            raise ConverterError("bad_audio", "This file is empty.")
        rebuilds.submit(job)
    except BaseException:  # also when the visitor disconnects
        shutil.rmtree(job.directory, ignore_errors=True)
        raise
    return JobCreated(job_id=job.id)


@app.get("/api/rebuilds/{job_id}")
def get_rebuild(job_id: str) -> RebuildSummary:
    """What was found, once the rebuild is done."""
    job = rebuilds.get(job_id)
    if job.status != "done":
        raise ConverterError("not_ready", "This rebuild isn't finished.")
    return RebuildSummary.model_validate(job.summary)


@app.get("/api/rebuilds/{job_id}/progress", response_class=StreamingResponse)
async def get_rebuild_progress(job_id: str) -> StreamingResponse:
    return progress_response(rebuilds.get(job_id))


@app.head("/api/rebuilds/{job_id}/file", include_in_schema=False)
@app.get("/api/rebuilds/{job_id}/file", response_class=FileResponse)
def get_rebuild_file(job_id: str) -> FileResponse:
    return file_response(rebuilds.get(job_id))


@app.delete("/api/rebuilds/{job_id}", status_code=204)
def delete_rebuild(job_id: str) -> None:
    rebuilds.delete(job_id)
