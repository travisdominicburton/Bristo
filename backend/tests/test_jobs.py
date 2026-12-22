import threading
import time

import pytest

import config
from services import downloader
from services.downloader import Converted, ConverterError, Progress
from services.jobs import TERMINAL, TRANSITIONS, InvalidTransition, Job, JobStore

URL = "https://youtu.be/aqz-KE-bpKQ"


def wait_for(condition, timeout=5):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DOWNLOAD_DIR", tmp_path)
    store = JobStore(workers=1)
    yield store
    store.shutdown()


@pytest.fixture
def paused(monkeypatch):
    """A conversion that reports progress repeatedly until released."""
    release = threading.Event()

    def fake(url, fmt, quality, output_dir, on_progress):
        output_dir.mkdir()
        path = output_dir / f"output.{fmt}"
        path.write_bytes(b"data")
        while not release.wait(0.005):
            on_progress(Progress("downloading", 50.0, 1000.0, 3))
        on_progress(Progress("converting", 100.0))
        return Converted(path, "Title.mp3")

    monkeypatch.setattr(downloader, "convert", fake)
    yield release
    release.set()


@pytest.mark.parametrize("start", TRANSITIONS)
@pytest.mark.parametrize("end", TRANSITIONS)
def test_only_listed_transitions_are_allowed(start, end):
    job = Job(URL, "mp3", "192", progress=Progress(start, 0.0))
    if end in TRANSITIONS[start]:
        job.advance(Progress(end, 0.0))
        assert job.status == end
    else:
        with pytest.raises(InvalidTransition):
            job.advance(Progress(end, 0.0))
        assert job.status == start


def test_finished_jobs_never_change():
    assert all(TRANSITIONS[status] == set() for status in TERMINAL)


def test_job_runs_to_done(store, paused):
    job = store.create(URL, "mp3", "192")
    wait_for(lambda: job.progress.percent == 50.0)
    assert job.status == "downloading"
    paused.set()
    wait_for(lambda: job.status == "done")
    assert job.result.path.read_bytes() == b"data"


def test_second_job_waits_its_turn(store, paused):
    first, second = (store.create(URL, "mp3", "192") for _ in range(2))
    wait_for(lambda: first.status == "downloading")
    assert second.status == "queued"
    paused.set()
    wait_for(lambda: second.status == "done")


@pytest.mark.parametrize("raised,code", [
    (ConverterError("private", "This video is private."), "private"),
    (RuntimeError("secret internal detail"), "failed"),
])
def test_failures_become_safe_errors(store, monkeypatch, raised, code):
    def fake(*_):
        raise raised

    monkeypatch.setattr(downloader, "convert", fake)
    job = store.create(URL, "mp3", "192")
    wait_for(lambda: job.status == "error")
    assert job.error.code == code
    assert "secret" not in job.error.message


def test_bad_input_creates_no_job(store):
    with pytest.raises(ConverterError):
        store.create("https://example.com", "mp3", "192")
    with pytest.raises(ConverterError):
        store.create(URL, "mp3", "720")
    assert store._jobs == {}


@pytest.mark.parametrize("finished", [True, False])
def test_delete_removes_files(store, paused, finished):
    job = store.create(URL, "mp3", "192")
    wait_for(lambda: job.progress.percent == 50.0)
    if finished:
        paused.set()
        wait_for(lambda: job.status == "done")
    store.delete(job.id)
    wait_for(lambda: not job.directory.exists())
    assert store.find(job.id) is None
    with pytest.raises(ConverterError):
        store.delete(job.id)


def test_deleted_queued_job_never_runs(store, paused):
    first, second = (store.create(URL, "mp3", "192") for _ in range(2))
    store.delete(second.id)
    paused.set()
    wait_for(lambda: first.status == "done")
    assert second.future.cancelled()
    assert not second.directory.exists()
