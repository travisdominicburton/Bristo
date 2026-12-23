"""Rebuild jobs: the same queue as conversions, but starting from an uploaded file."""

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import config
from services.downloader import Converted, ConverterError, Progress
from services.jobs import Job, JobStore

STAGES = ("reading", "separating", "drums", "instruments", "notes", "packing", "checking")


def folder() -> Path:
    # Apart from the conversions, whose cleanup would see these as leftovers.
    return config.DOWNLOAD_DIR / "rebuilds"


@dataclass
class RebuildJob(Job):
    url: str = ""
    format: str = "zip"
    quality: str = ""
    title: str = "Instrumental"
    bpm: float | None = None
    summary: dict | None = field(default=None, repr=False)

    # Stages only move forward, and any of them can fail.
    transitions = {
        "queued": {STAGES[0], "error"},
        **{s: {*STAGES[i:], "done", "error"} for i, s in enumerate(STAGES)},
        "done": set(),
        "error": set(),
    }
    first_status = STAGES[0]
    failed_message = "Something went wrong while taking this track apart."

    @property
    def directory(self) -> Path:
        return folder() / self.id

    @property
    def source(self) -> Path:
        return self.directory / "source"

    def work(self, update: Callable[[Progress], None]) -> Converted:
        try:
            # Imported here so the converter still runs without the audio packages.
            from services.rebuild.pipeline import rebuild
        except ImportError as exc:
            raise ConverterError(
                "not_installed",
                "Beat rebuilding isn't installed yet. Run: pip install -r requirements-rebuild.txt",
            ) from exc
        try:
            result, self.summary = rebuild(
                self.source, self.title, self.bpm, self.directory,
                lambda stage, percent: update(Progress(stage, percent)),
            )
        except MemoryError:
            raise ConverterError(
                "too_large", "There isn't enough memory for this track. Try a shorter one."
            ) from None
        finally:
            self.source.unlink(missing_ok=True)
            shutil.rmtree(self.directory / "work", ignore_errors=True)
        return result


def create_store() -> JobStore:
    # One at a time: a rebuild uses all of the processor and a lot of memory.
    return JobStore(workers=1, folder=folder)
