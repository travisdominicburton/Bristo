"""Kit to song: the enhancer, and the uploads and downloads around it."""

import io
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402
import songs  # noqa: E402
from kit import master  # noqa: E402
from kit.audio import SR, KitError, db  # noqa: E402

T = np.arange(SR * 6) / SR


def stereo(x):
    return np.stack([x, x], 1).astype(np.float32)


def stems():
    """An 808 and a wide, bright noise."""
    noise = np.random.default_rng(1).normal(0, .04, (len(T), 2)).astype(np.float32)
    return {"01_Bass": stereo(.6 * np.sin(2 * np.pi * 45 * T)), "02_Hat": noise * (T % .5 < .1)[:, None]}


def wav(x, subtype="PCM_16"):
    f = io.BytesIO()
    sf.write(f, x, SR, subtype=subtype, format="WAV")
    return f.getvalue()


def as_zip(files):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return f.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "JOBS", tmp_path / "jobs")
    server.jobs.clear()
    with TestClient(server.app) as c:
        yield c


def finish(client, response):
    assert response.status_code == 202, response.text
    for _ in range(600):
        song = client.get(f"/api/songs/{response.json()['id']}").json()
        if song["status"] in ("done", "error"):
            return song
        time.sleep(.05)
    raise AssertionError("never finished")


def upload(client, parts=None, **form):
    parts = parts or stems()
    return client.post("/api/songs", files=[("files", (f"{n}.wav", wav(x))) for n, x in parts.items()], data=form)


def test_mix_is_exactly_the_stems_added_up(tmp_path):
    for name, x in stems().items():
        (tmp_path / f"{name}.wav").write_bytes(wav(x, "FLOAT"))
    mix = master.mix_stems(sorted(tmp_path.iterdir()))
    whole = sum(stems().values())
    assert len(mix) == pytest.approx(len(whole), abs=SR // 2)
    assert np.abs(mix - whole[:len(mix)]).max() < 1e-5


@pytest.mark.parametrize("strength", master.STRENGTHS)
def test_enhanced_songs_never_clip_and_are_not_quieter(strength):
    song = sum(stems().values())
    out = master.enhance(song, strength)
    assert out.shape == song.shape and np.isfinite(out).all()
    assert master.true_peak_db(out) <= master.CEILING_DB + .1
    assert master.measure_lufs(out) >= master.measure_lufs(master.trim(song)) - .1


def test_limiter_keeps_a_loud_808_clean():
    out = master.limit(stereo(1.4 * np.sin(2 * np.pi * 45 * T)))
    middle = out[SR:SR * 5, 0]
    power = np.abs(np.fft.rfft(middle * np.hanning(len(middle)))) ** 2
    f = np.fft.rfftfreq(len(middle), 1 / SR)
    tone = np.abs(f - 45) < 3
    assert 10 * np.log10(power[~tone].sum() / power[tone].sum()) < -40


def test_tone_moves_towards_the_target_within_its_limits():
    noise = np.random.default_rng(2).normal(0, .1, (SR * 4, 2)).astype(np.float32)  # far too bright
    gains = master.tone_gains(noise, 1)
    assert gains[-1] == -master.MOST_CUT[-1] and (gains <= master.MOST_BOOST).all() and (gains >= -master.MOST_CUT).all()
    change = master.band_levels(master.equalize(noise, gains)) - master.band_levels(noise)
    assert change[2:] == pytest.approx(gains[2:], abs=.7)


def test_widening_keeps_the_mono_sound_and_central_bass():
    side = .02 * np.sin(2 * np.pi * 1000 * T) + .02 * np.sin(2 * np.pi * 30 * T)
    x = stereo(.3 * np.sin(2 * np.pi * 440 * T)) + np.stack([side, -side], 1).astype(np.float32)
    y = master.widen(x, 3)
    assert np.abs(y.mean(1) - x.mean(1)).max() < 1e-6
    f = np.abs(np.fft.rfft((y[:, 0] - y[:, 1]) / 2)) / np.abs(np.fft.rfft((x[:, 0] - x[:, 1]) / 2)).max()
    assert db(f[6000]) > 1.5 and db(f[180]) < -10


def test_folder_becomes_every_kind_of_file(client):
    song = finish(client, upload(client, title="My: Song", artist="Me"))
    assert (song["status"], song["tracks"]) == ("done", 2), song
    base = f"/api/songs/{song['id']}"
    sizes = {}
    for fmt in ("mp3", "mp4"):
        for quality in ("128", "192", "320"):
            r = client.get(f"{base}/file", params={"version": "strong", "format": fmt, "quality": quality})
            assert r.status_code == 200 and f"My%20Song.{fmt}" in r.headers["content-disposition"]
            sizes[fmt, quality] = len(r.content)
            path = server.JOBS / f"check.{fmt}"
            path.write_bytes(r.content)
            info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_format", str(path)],
                                             capture_output=True).stdout)
            assert [s["codec_name"] for s in info["streams"]] == ["mp3" if fmt == "mp3" else "aac"]
            assert (info["format"]["tags"]["title"], info["format"]["tags"]["artist"]) == ("My: Song", "Me")
    assert sizes["mp3", "128"] < sizes["mp3", "192"] < sizes["mp3", "320"]
    for version in songs.VERSIONS:
        assert client.get(f"{base}/preview/{version}").status_code == 200
    assert not (songs.folder_of(song["id"]) / "stems").exists()
    songs.load_songs()
    assert client.get(base).json()["status"] == "done"  # still there after a restart
    assert client.delete(base).status_code == 204
    assert client.get(base).status_code == 404 and not songs.folder_of(song["id"]).exists()


def test_zip_uses_only_the_stems_and_ignores_its_paths(client):
    parts = {f"Kit/01_Stems/{n}.wav": wav(x) for n, x in stems().items()}
    data = as_zip(parts | {"Kit/02_Sampler/01.wav": b"x", "../../evil/01_Stems/a.wav": wav(stems()["01_Bass"])})
    song = finish(client, client.post("/api/songs", files={"archive": ("k.zip", data)}))
    assert (song["status"], song["tracks"]) == ("done", 3)
    assert not list(server.JOBS.parent.rglob("evil"))


def test_a_kit_made_here_can_be_used(client):
    folder = server.JOBS / ("a" * 12)
    folder.mkdir()
    (folder / "X_140BPM_BandLab_Kit.zip").write_bytes(as_zip({"01_Stems/a.wav": wav(stems()["01_Bass"])}))
    assert finish(client, client.post("/api/songs", data={"kit": "a" * 12}))["status"] == "done"
    assert client.post("/api/songs", data={"kit": "b" * 12}).status_code == 404
    assert client.post("/api/songs", data={"kit": "../secret"}).status_code == 422


def test_problems_are_explained_and_leave_nothing_behind(client):
    assert client.post("/api/songs").status_code == 422
    assert client.post("/api/songs", files={"files": ("a.exe", b"x")}).status_code == 422
    assert client.post("/api/songs", files={"archive": ("a.zip", b"not a zip")}).status_code == 422
    assert "01_Stems" in client.post("/api/songs", files={"archive": ("a.zip", as_zip({"a.wav": b"x"}))}).json()["detail"]
    assert finish(client, client.post("/api/songs", files={"files": ("a.wav", b"junk")}))["error"] == "This file couldn't be read as audio."
    assert "silent" in finish(client, upload(client, {"a": np.zeros((SR, 2))}))["error"]
    assert client.post("/api/songs", content=b"", headers={"content-length": str(3 * 1024 ** 3)}).status_code == 413
    time.sleep(.2)
    assert not [f for f in (server.JOBS / "songs").iterdir()]


@pytest.mark.parametrize("fmt", ["mp3", "mp4"])
def test_compressed_files_do_not_clip(tmp_path, fmt):
    rng = np.random.default_rng(3)
    hits = np.clip(rng.normal(0, 1, (len(T), 2)) * np.exp(-(T % .25) * 30)[:, None], -.89, .89)
    sf.write(tmp_path / "a.flac", hits, SR, subtype="PCM_24")
    master._encode(tmp_path / "a.flac", tmp_path / "raw", fmt, "128", "", "", 0)
    assert master.true_peak_db(master.decode(tmp_path / "raw")) > 0  # the problem is real
    master.encode(tmp_path / "a.flac", tmp_path / "out", fmt, "128")
    assert master.true_peak_db(master.decode(tmp_path / "out")) <= 0


def test_size_limits(client, monkeypatch):
    monkeypatch.setattr(songs, "MAX_FILES", 1)
    assert upload(client).status_code == 422
    monkeypatch.setattr(songs, "MAX_FILES", 40)
    monkeypatch.setattr(songs, "MAX_BYTES", 1000)
    monkeypatch.setattr(master, "MAX_SECONDS", 1)
    with pytest.raises(songs.HTTPException):
        songs.copy_limited(io.BytesIO(b"x" * 2000), server.JOBS / "x", 1000)


def test_too_long_is_refused(tmp_path, monkeypatch):
    (tmp_path / "a.wav").write_bytes(wav(stems()["01_Bass"]))
    monkeypatch.setattr(master, "MAX_SECONDS", 2)
    with pytest.raises(KitError):
        master.mix_stems([tmp_path / "a.wav"])


def test_page(client):
    assert "Kit to song" in client.get("/songs").text
