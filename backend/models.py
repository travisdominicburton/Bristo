"""Request and response models for the API."""

from typing import Literal

from pydantic import BaseModel, Field


class ConvertRequest(BaseModel):
    url: str = Field(max_length=2048)
    format: Literal["mp3", "mp4"]
    # Which qualities go with which format is checked by downloader.validate_options.
    quality: Literal["128", "192", "320", "480", "720", "1080"]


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
