import os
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


def test_finished_jobs_expire(store, paused, monkeypatch):
    job = store.create(URL, "mp3", "192")
    wait_for(lambda: job.progress.percent == 50.0)
    monkeypatch.setattr(config, "FILE_TTL_MINUTES", 0)
    store.clean_up()
    assert store.find(job.id) is job  # still running
    paused.set()
    wait_for(lambda: job.status == "done")

    monkeypatch.setattr(config, "FILE_TTL_MINUTES", 30)
    store.clean_up()
    assert job.result.path.is_file()
    job.finished_at -= 30 * 60
    store.clean_up()
    assert store.find(job.id) is None
    assert not job.directory.exists()


def test_failed_jobs_expire(store, monkeypatch):
    def fail(*_):
        raise ConverterError("private", "message")

    monkeypatch.setattr(downloader, "convert", fail)
    job = store.create(URL, "mp3", "192")
    wait_for(lambda: job.status == "error")
    job.finished_at -= 30 * 60
    store.clean_up()
    assert store.find(job.id) is None


def test_only_old_abandoned_job_folders_are_removed(store, tmp_path):
    hour_ago = time.time() - 3600
    old, recent, active, cli = "a" * 32, "b" * 32, "c" * 32, "cli-" + "d" * 32
    for name in (old, recent, active, cli, "holiday"):
        file = tmp_path / name / "output.mp3"
        file.parent.mkdir()
        file.write_bytes(b"data")
        if name != active:
            os.utime(file, (hour_ago, hour_ago))
        if name != recent:
            os.utime(file.parent, (hour_ago, hour_ago))
    store.clean_up()
    assert {p.name for p in tmp_path.iterdir()} == {recent, active, cli, "holiday"}


def test_cleanup_without_a_download_folder(store, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DOWNLOAD_DIR", tmp_path / "missing")
    store.clean_up()


def test_shutdown_removes_finished_files(store, paused):
    paused.set()
    job = store.create(URL, "mp3", "192")
    wait_for(lambda: job.status == "done")
    store.shutdown()
    assert not job.directory.exists()


def test_file_still_being_sent_when_it_expires_is_removed_later(store, paused):
    paused.set()
    job = store.create(URL, "mp3", "192")
    wait_for(lambda: job.status == "done")
    hour_ago = time.time() - 3600
    os.utime(job.result.path, (hour_ago, hour_ago))
    os.utime(job.directory, (hour_ago, hour_ago))
    job.finished_at -= 3600
    with job.result.path.open("rb") as sending:
        store.clean_up()
        assert store.find(job.id) is None
        assert sending.read() == b"data"
    store.clean_up()
    assert not job.directory.exists()
