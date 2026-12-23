"""Request and response models for the API."""

from typing import Literal

from pydantic import BaseModel, Field


class JobRequest(BaseModel):
    url: str = Field(max_length=2048)
    format: Literal["mp3", "mp4"]
    # Which qualities go with which format is checked by downloader.validate_options.
    quality: Literal["128", "192", "320", "480", "720", "1080"]


class JobCreated(BaseModel):
    job_id: str


class Metadata(BaseModel):
    id: str
    title: str | None
    thumbnail: str | None
    duration: float | None
    uploader: str | None


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class JobProgress(BaseModel):
    """One progress event."""

    status: Literal["queued", "downloading", "converting", "done", "error"]
    percent: float
    speed: float | None = None  # bytes per second
    eta: int | None = None  # seconds
    title: str | None = None  # known once the download starts
    error: ErrorDetail | None = None
