"""In-memory job store that runs conversions in background threads.

Jobs live in this process only, so run the API with a single worker.
"""

import logging
import shutil
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import config
from services import downloader
from services.downloader import ConversionCancelled, Converted, ConverterError, Progress

logger = logging.getLogger(__name__)

TERMINAL = {"done", "error"}
TRANSITIONS = {
    "queued": {"downloading", "error"},
    # Straight to done when the download is already in the right format.
    "downloading": {"downloading", "converting", "done", "error"},
    "converting": {"converting", "done", "error"},
    "done": set(),
    "error": set(),
}


class InvalidTransition(Exception):
    pass


@dataclass
class Job:
    url: str
    format: str
    quality: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    progress: Progress = Progress("queued", 0.0)
    error: ConverterError | None = None
    result: Converted | None = None
    cancelled: bool = False
    future: Future | None = None

    @property
    def status(self) -> str:
        return self.progress.status

    @property
    def directory(self) -> Path:
        return config.DOWNLOAD_DIR / self.id

    def advance(self, progress: Progress) -> None:
        if progress.status not in TRANSITIONS[self.status]:
            raise InvalidTransition(f"{self.status} -> {progress.status}")
        self.progress = progress


class JobStore:
    def __init__(self, workers: int):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="convert")

    def create(self, url: str, fmt: str, quality: str) -> Job:
        """Queue a conversion. Bad input raises here, before a job exists."""
        downloader.validate_options(fmt, quality)
        job = Job(downloader.normalize_url(url), fmt, quality)
        with self._lock:
            self._jobs[job.id] = job
            job.future = self._pool.submit(self._run, job)
        return job

    def find(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def get(self, job_id: str) -> Job:
        job = self.find(job_id)
        if job is None:
            raise ConverterError("job_not_found", "This conversion no longer exists.")
        return job

    def delete(self, job_id: str) -> None:
        """Forget a job, stopping it if it is running, and remove its files."""
        with self._lock:
            job = self._jobs.pop(job_id, None)
            if job is None:
                raise ConverterError("job_not_found", "This conversion no longer exists.")
            job.cancelled = True
            job.future.cancel()
            finished = job.status == "done"
        # A running job removes its own files when it notices the cancellation.
        if finished:
            shutil.rmtree(job.directory, ignore_errors=True)

    def shutdown(self) -> None:
        with self._lock:
            for job in self._jobs.values():
                job.cancelled = True
        self._pool.shutdown(wait=True, cancel_futures=True)

    def _update(self, job: Job, progress: Progress) -> None:
        with self._lock:
            if job.cancelled:
                raise ConversionCancelled
            job.advance(progress)

    def _run(self, job: Job) -> None:
        try:
            self._update(job, Progress("downloading", 0.0))
            job.result = downloader.convert(
                job.url, job.format, job.quality, job.directory, lambda p: self._update(job, p)
            )
            self._update(job, Progress("done", 100.0))
        except ConversionCancelled:
            shutil.rmtree(job.directory, ignore_errors=True)
        except Exception as exc:
            if not isinstance(exc, ConverterError):
                logger.exception("Job %s failed unexpectedly", job.id)
                exc = ConverterError("failed", "Something went wrong while processing this video.")
            with self._lock:
                job.error = exc
                job.advance(Progress("error", job.progress.percent))
