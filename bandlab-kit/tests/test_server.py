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
