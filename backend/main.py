"""FastAPI app: routes, CORS, and error responses."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

import config
from models import ErrorDetail, ErrorResponse, JobCreated, JobProgress, JobRequest, Metadata
from services import downloader
from services.downloader import ConverterError
from services.jobs import TERMINAL, Job, JobStore

MEDIA_TYPES = {"mp3": "audio/mpeg", "mp4": "video/mp4"}

PROGRESS_INTERVAL_SECONDS = 0.25
KEEPALIVE_SECONDS = 15

# Anything not listed is a problem with the video or the link: 422.
ERROR_STATUS = {
    "unavailable": 404,
    "job_not_found": 404,
    "not_ready": 409,
    "too_large": 413,
    "failed": 500,
    "ffmpeg": 500,
    "network": 502,
    "blocked": 503,
}

jobs = JobStore(config.MAX_CONCURRENT_JOBS)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await asyncio.to_thread(jobs.shutdown)


app = FastAPI(title="YT2MP3", lifespan=lifespan, responses={422: {"model": ErrorResponse}})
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


# Plain functions, not async, so FastAPI runs their blocking work in a thread.


@app.get("/api/metadata", response_model=Metadata)
def get_metadata(url: Annotated[str, Query(max_length=2048)]) -> dict:
    return downloader.get_metadata(url)


@app.post("/api/jobs", status_code=202)
def create_job(request: JobRequest) -> JobCreated:
    return JobCreated(job_id=jobs.create(request.url, request.format, request.quality).id)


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
    return StreamingResponse(
        progress_stream(jobs.get(job_id)),
        media_type="text/event-stream",
        # X-Accel-Buffering stops nginx from holding events back.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/jobs/{job_id}/file", response_class=FileResponse)
def get_file(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if job.status != "done":
        raise ConverterError("not_ready", "This file isn't ready to download.")
    return FileResponse(
        job.result.path, media_type=MEDIA_TYPES[job.format], filename=job.result.filename
    )


@app.delete("/api/jobs/{job_id}", status_code=204)
def delete_job(job_id: str) -> None:
    jobs.delete(job_id)
