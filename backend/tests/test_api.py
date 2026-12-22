import os

import pytest
from fastapi.testclient import TestClient

import config
import main
from services import downloader
from services.downloader import Converted, ConverterError

URL = "https://youtu.be/aqz-KE-bpKQ"
BODY = {"url": URL, "format": "mp3", "quality": "192"}


@pytest.fixture
def client():
    return TestClient(main.app)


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
def test_convert_rejects_bad_input(client, change, code):
    response = client.post("/api/convert", json=BODY | change)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


def test_convert_sends_file_then_deletes_it(client, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DOWNLOAD_DIR", tmp_path)

    def fake(url, fmt, quality, output_dir, on_progress):
        output_dir.mkdir()
        path = output_dir / "output.mp3"
        path.write_bytes(b"audio")
        return Converted(path, "Café.mp3")

    monkeypatch.setattr(downloader, "convert", fake)
    response = client.post("/api/convert", json=BODY)
    assert response.content == b"audio"
    assert response.headers["content-type"] == "audio/mpeg"
    assert "Caf%C3%A9.mp3" in response.headers["content-disposition"]
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("origin,allowed", [
    ("http://localhost:5173", True), ("https://evil.example", False),
])
def test_cors(client, monkeypatch, origin, allowed):
    response = client.options("/api/convert", headers={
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
