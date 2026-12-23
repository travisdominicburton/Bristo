"""In-memory job store that runs conversions in background threads.

Jobs live in this process only, so run the API with a single worker.
"""

import logging
import re
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import config
from services import downloader
from services.downloader import ConversionCancelled, Converted, ConverterError, Progress

logger = logging.getLogger(__name__)

# Folders the CLI makes don't match, so cleanup leaves them alone.
JOB_FOLDER = re.compile(r"[0-9a-f]{32}")

TERMINAL = {"done", "error"}
TRANSITIONS = {
    "queued": {"downloading", "error"},
    # Straight to done when the download is already in the right format.
    "downloading": {"downloading", "converting", "done", "error"},
    "converting": {"converting", "done", "error"},
    "done": set(),
    "error": set(),
}
FAILED = "Something went wrong while processing this video."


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
    finished_at: float | None = None  # time.monotonic()

    @property
    def status(self) -> str:
        return self.progress.status

    @property
    def directory(self) -> Path:
        return config.DOWNLOAD_DIR / self.id

    # What the job store needs to know about a kind of job. RebuildJob overrides these.
    transitions = TRANSITIONS
    first_status = "downloading"
    failed_message = FAILED

    def work(self, update: Callable[[Progress], None]) -> Converted:
        return downloader.convert(self.url, self.format, self.quality, self.directory, update)

    def advance(self, progress: Progress) -> None:
        if progress.status not in self.transitions[self.status]:
            raise InvalidTransition(f"{self.status} -> {progress.status}")
        self.progress = progress
        if progress.status in TERMINAL:
            self.finished_at = time.monotonic()


def last_modified(folder: Path) -> float:
    return max(path.stat().st_mtime for path in (folder, *folder.iterdir()))


class JobStore:
    def __init__(self, workers: int, folder: Callable[[], Path] = lambda: config.DOWNLOAD_DIR):
        self._folder = folder
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="convert")

    def create(self, url: str, fmt: str, quality: str) -> Job:
        """Queue a conversion. Bad input raises here, before a job exists."""
        downloader.validate_options(fmt, quality)
        return self.submit(Job(downloader.normalize_url(url), fmt, quality))

    def submit(self, job: Job) -> Job:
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
            never_ran = job.future.cancel()
            finished = job.status == "done"
        # A running job removes its own files when it notices the cancellation.
        if finished or never_ran:
            shutil.rmtree(job.directory, ignore_errors=True)

    def clean_up(self) -> None:
        """Forget jobs that finished too long ago, and delete their files."""
        ttl = config.FILE_TTL_MINUTES * 60
        now = time.monotonic()
        with self._lock:
            expired = [
                job for job in self._jobs.values()
                if job.finished_at is not None and now - job.finished_at >= ttl
            ]
            for job in expired:
                del self._jobs[job.id]
        for job in expired:
            shutil.rmtree(job.directory, ignore_errors=True)
        self._remove_orphans(ttl)

    def _remove_orphans(self, ttl: float) -> None:
        """Delete old job folders that no job owns.

        They are left by a crash, or on Windows by a download that was still being sent
        when its job was removed.
        """
        root = self._folder()
        if not root.is_dir():
            return
        for folder in root.iterdir():
            if not JOB_FOLDER.fullmatch(folder.name) or self.find(folder.name):
                continue
            try:
                if time.time() - last_modified(folder) >= ttl:
                    shutil.rmtree(folder)
            except OSError:
                logger.info("Couldn't remove %s yet", folder.name)

    def shutdown(self) -> None:
        """Stop everything. Jobs aren't kept across restarts, so their files go too."""
        with self._lock:
            jobs = list(self._jobs.values())
            for job in jobs:
                job.cancelled = True
        self._pool.shutdown(wait=True, cancel_futures=True)
        for job in jobs:
            shutil.rmtree(job.directory, ignore_errors=True)

    def _update(self, job: Job, progress: Progress) -> None:
        with self._lock:
            if job.cancelled:
                raise ConversionCancelled
            job.advance(progress)

    def _run(self, job: Job) -> None:
        try:
            self._update(job, Progress(job.first_status, 0.0))
            job.result = job.work(lambda p: self._update(job, p))
            self._update(job, Progress("done", 100.0))
        except ConversionCancelled:
            shutil.rmtree(job.directory, ignore_errors=True)
        except Exception as exc:
            if not isinstance(exc, ConverterError):
                logger.exception("Job %s failed unexpectedly", job.id)
                exc = ConverterError("failed", job.failed_message)
            with self._lock:
                job.error = exc
                job.advance(Progress("error", job.progress.percent))
