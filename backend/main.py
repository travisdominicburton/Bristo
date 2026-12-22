"""FastAPI app: routes, CORS, and error responses."""

import shutil
import uuid
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask

import config
from models import ConvertRequest, ErrorDetail, ErrorResponse, Metadata
from services import downloader
from services.downloader import ConverterError

MEDIA_TYPES = {"mp3": "audio/mpeg", "mp4": "video/mp4"}

# Anything not listed is a problem with the video or the link: 422.
ERROR_STATUS = {
    "unavailable": 404,
    "too_large": 413,
    "failed": 500,
    "ffmpeg": 500,
    "blocked": 503,
    "network": 502,
}

app = FastAPI(title="YT2MP3", responses={422: {"model": ErrorResponse}})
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


# These are plain functions, not async, so FastAPI runs the blocking work in a thread.


@app.get("/api/metadata", response_model=Metadata)
def get_metadata(url: Annotated[str, Query(max_length=2048)]) -> dict:
    return downloader.get_metadata(url)


@app.post("/api/convert", response_class=FileResponse)
def convert(request: ConvertRequest) -> FileResponse:
    """Convert and return the file in one request. Phase 3 replaces this with jobs."""
    output_dir = config.DOWNLOAD_DIR / uuid.uuid4().hex
    result = downloader.convert(
        request.url, request.format, request.quality, output_dir, lambda _: None
    )
    return FileResponse(
        result.path,
        media_type=MEDIA_TYPES[request.format],
        filename=result.filename,
        background=BackgroundTask(shutil.rmtree, output_dir, ignore_errors=True),
    )
