import json
import os
import time

import pytest
from fastapi.testclient import TestClient

import config
import main
from services import downloader
from services.downloader import Converted, ConverterError, Progress
from services.jobs import JobStore

URL = "https://youtu.be/aqz-KE-bpKQ"
BODY = {"url": URL, "format": "mp3", "quality": "192"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DOWNLOAD_DIR", tmp_path)
    monkeypatch.setattr(main, "PROGRESS_INTERVAL_SECONDS", 0.01)
    store = JobStore(workers=1)
    monkeypatch.setattr(main, "jobs", store)
    yield TestClient(main.app)
    store.shutdown()


def raising(code):
    def fake(*_):
        raise ConverterError(code, "message")
    return fake


def test_metadata(client, monkeypatch):
    meta = {"id": "x", "title": "T", "thumbnail": None, "duration": 635, "uploader": "Blender"}
    monkeypatch.setattr(downloader, "get_metadata", lambda url: meta)
    response = client.get("/api/metadata", params={"url": URL})
    assert response.status_code == 200
    assert response.json() == meta


def test_metadata_rejects_other_sites(client):
    response = client.get("/api/metadata", params={"url": "https://example.com/watch?v=x"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_url"


@pytest.mark.parametrize("code,status", [
    ("private", 422), ("unavailable", 404), ("too_large", 413), ("blocked", 503), ("network", 502),
])
def test_error_statuses(client, monkeypatch, code, status):
    monkeypatch.setattr(downloader, "get_metadata", raising(code))
    response = client.get("/api/metadata", params={"url": URL})
    assert response.status_code == status
    assert response.json() == {"error": {"code": code, "message": "message"}}


@pytest.mark.parametrize("change,code", [
    ({"format": "wav"}, "invalid_request"),
    ({"quality": 192}, "invalid_request"),
    ({"url": "x" * 3000}, "invalid_request"),
    ({"quality": "720"}, "invalid_quality"),
])
def test_job_rejects_bad_input(client, change, code):
    response = client.post("/api/jobs", json=BODY | change)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def fake_convert(url, fmt, quality, output_dir, on_progress):
    output_dir.mkdir()
    path = output_dir / f"output.{fmt}"
    path.write_bytes(b"audio")
    on_progress(Progress("downloading", 40.0, 1000.0, 3))
    time.sleep(0.1)
    on_progress(Progress("converting", 100.0))
    time.sleep(0.1)
    return Converted(path, "Café.mp3")


def test_job_from_start_to_finish(client, monkeypatch):
    monkeypatch.setattr(downloader, "convert", fake_convert)
    response = client.post("/api/jobs", json=BODY)
    assert response.status_code == 202
    job = f"/api/jobs/{response.json()['job_id']}"

    response = client.get(f"{job}/progress")
    assert response.headers["content-type"].startswith("text/event-stream")
    seen = events(response)
    assert {"status": "downloading", "percent": 40.0, "speed": 1000.0, "eta": 3, "error": None} in seen
    assert [e["status"] for e in seen][-2:] == ["converting", "done"]

    response = client.get(f"{job}/file")
    assert response.content == b"audio"
    assert response.headers["content-type"] == "audio/mpeg"
    assert "Caf%C3%A9.mp3" in response.headers["content-disposition"]

    assert client.delete(job).status_code == 204
    assert list(config.DOWNLOAD_DIR.iterdir()) == []
    for response in (client.get(f"{job}/progress"), client.get(f"{job}/file"), client.delete(job)):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "job_not_found"


def test_failed_job_reports_error_and_has_no_file(client, monkeypatch):
    monkeypatch.setattr(downloader, "convert", raising("private"))
    job = f"/api/jobs/{client.post('/api/jobs', json=BODY).json()['job_id']}"
    last = events(client.get(f"{job}/progress"))[-1]
    assert last["status"] == "error"
    assert last["error"] == {"code": "private", "message": "message"}
    response = client.get(f"{job}/file")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "not_ready"


@pytest.mark.parametrize("origin,allowed", [
    ("http://localhost:5173", True), ("https://evil.example", False),
])
def test_cors(client, monkeypatch, origin, allowed):
    response = client.options("/api/jobs", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    })
    assert (response.headers.get("access-control-allow-origin") == origin) is allowed


def test_env_file_does_not_override_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("YT_TEST_SET", "real")
    monkeypatch.setenv("YT_TEST_NEW", "")
    monkeypatch.delenv("YT_TEST_NEW")
    env = tmp_path / ".env"
    env.write_text("# YT_TEST_NO=1\n\nYT_TEST_SET=file\nYT_TEST_NEW = a=b \n")
    config.load_env_file(env)
    assert os.environ["YT_TEST_SET"] == "real"
    assert os.environ["YT_TEST_NEW"] == "a=b"
    assert not any("YT_TEST_NO" in key for key in os.environ)
