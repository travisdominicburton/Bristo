"""The web server, with a stand-in for the slow pipeline."""

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "JOBS", tmp_path / "jobs")
    server.jobs.clear()
    with TestClient(server.app) as c:
        yield c


def send(client, name="beat.mp3", data=b"not audio", **form):
    return client.post("/api/kits", files={"file": (name, data)}, data={"owned": "true", **form})


def finish(client, job_id):
    for _ in range(300):
        job = client.get(f"/api/kits/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(.1)
    raise AssertionError("never finished")


def test_needs_confirmation(client):
    assert client.post("/api/kits", files={"file": ("a.mp3", b"x")}).status_code == 422


def test_rejects_other_files_and_bad_tempo(client):
    assert send(client, "a.exe").status_code == 422
    assert send(client, bpm="5").status_code == 422
    assert send(client, data=b"").status_code == 422


def test_unreadable_audio_is_explained_and_deletable(client):
    job = finish(client, send(client, title="--bpm=1").json()["id"])
    assert job["status"] == "error" and "couldn't be read" in job["error"]
    assert job["title"] == "--bpm=1"
    assert client.delete(f"/api/kits/{job['id']}").status_code == 204
    assert client.get(f"/api/kits/{job['id']}").status_code == 404
    assert not (server.JOBS / job["id"]).exists()


def test_other_sites_are_refused(client):
    r = client.post("/api/kits", files={"file": ("a.mp3", b"x")}, data={"owned": "true"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.get("/api/kits", headers={"host": "evil.example"}).status_code == 400


def test_both_pages(client):
    assert "BandLab Kit Maker" in client.get("/kits").text
    assert "YT2MP3" in client.get("/").text


def test_converter_answers_beside_the_kit_maker(client):
    r = client.get("/api/metadata", params={"url": "https://example.com/not-youtube"})
    assert r.status_code == 422 and r.json()["error"]["message"]
    assert client.get("/api/jobs/nope/file").json()["error"]["code"] == "job_not_found"


LINK = "https://youtu.be/aqz-KE-bpKQ"


def link(client, url=LINK, **form):
    return client.post("/api/kits", data={"url": url, "owned": "true", **form})


def test_link_is_downloaded_then_made_into_a_kit(client, monkeypatch):
    calls = []

    def convert(url, fmt, quality, folder, on_progress, max_seconds, original):
        calls.append((url, max_seconds, original))
        folder.mkdir()
        (folder / "output.opus").write_bytes(b"not audio")
        on_progress(server.converter.downloader.Progress("downloading", 50.0))
        return server.converter.downloader.Converted(folder / "output.opus", "My Beat.mp3")

    monkeypatch.setattr(server.converter.downloader, "convert", convert)
    job = finish(client, link(client).json()["id"])
    assert calls == [("https://www.youtube.com/watch?v=aqz-KE-bpKQ", 600, True)]
    assert job["title"] == "My Beat"
    assert (server.JOBS / job["id"] / "source.opus").exists()
    # The stand-in file isn't audio, so reaching this error proves the pipeline received it.
    assert "couldn't be read" in job["error"]


def test_tiktok_link_is_accepted(client, monkeypatch):
    steps = []

    def convert(url, fmt, quality, folder, on_progress, max_seconds, original):
        steps.append((url, next(iter(server.jobs.values()))["step"]))
        raise server.converter.downloader.ConverterError("private", "This video is private.")

    monkeypatch.setattr(server.converter.downloader, "convert", convert)
    finish(client, link(client, "https://www.tiktok.com/@a/video/7668090902816017671?x=1").json()["id"])
    assert steps == [("https://www.tiktok.com/@/video/7668090902816017671", "Contacting TikTok")]


def test_link_problems_are_explained(client, monkeypatch):
    assert link(client, "https://example.com/x").status_code == 422
    assert client.post("/api/kits", data={"url": LINK}).status_code == 422
    assert client.post("/api/kits", data={"owned": "true"}).status_code == 422

    def refuse(*_, **__):
        raise server.converter.downloader.ConverterError("private", "This video is private.")

    monkeypatch.setattr(server.converter.downloader, "convert", refuse)
    job = finish(client, link(client).json()["id"])
    assert (job["status"], job["error"]) == ("error", "This video is private.")


def test_cancel_while_downloading(client, monkeypatch):
    stopped = []

    def slow(url, fmt, quality, folder, on_progress, max_seconds, original):
        try:
            for _ in range(200):
                on_progress(server.converter.downloader.Progress("downloading", 1.0))
                time.sleep(.02)
        except server.converter.downloader.ConversionCancelled:
            stopped.append(True)
            raise

    monkeypatch.setattr(server.converter.downloader, "convert", slow)
    job_id = link(client).json()["id"]
    waiting = link(client, "https://youtu.be/bbbbbbbbbbb").json()
    assert (waiting["status"], waiting["title"]) == ("queued", "youtube.com/watch?v=bbbbbbbbbbb")
    client.delete(f"/api/kits/{waiting['id']}")
    time.sleep(.2)
    assert client.delete(f"/api/kits/{job_id}").status_code == 204
    time.sleep(.3)
    assert stopped and not (server.JOBS / job_id).exists()
