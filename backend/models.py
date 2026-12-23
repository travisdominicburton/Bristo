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

    status: Literal[
        "queued", "downloading", "converting", "done", "error",
        # Rebuilds
        "reading", "separating", "drums", "instruments", "notes", "packing", "checking",
    ]
    percent: float
    speed: float | None = None  # bytes per second
    eta: int | None = None  # seconds
    error: ErrorDetail | None = None


class Stem(BaseModel):
    name: str
    kind: Literal["drums", "bass", "tonal"]
    notes: int
    overlap: float  # share of its sound that sits under a much louder stem, 0 to 1
    under: str  # the stem that covers it most


class Check(BaseModel):
    name: str
    passed: bool
    detail: str


class RebuildSummary(BaseModel):
    title: str
    bpm: float
    key: str
    key_relative: str
    bars: int
    duration: float
    engine: Literal["demucs", "basic"]
    stems: list[Stem]
    samples: int
    checks: list[Check]
    limits: list[str]
