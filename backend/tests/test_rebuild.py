"""Take a beat apart whose real stems are known, and compare."""

import io
import subprocess
import time
import zipfile

import mido
import numpy as np
import pytest
from fastapi.testclient import TestClient

import config
import main
from beat_factory import BPM, make_beat, onset_score, sdr
from services import rebuilds
from services.downloader import ConverterError
from services.rebuild import audio, drums, notes, pipeline, separate, timing, tonal

DRUMS = ("Kick", "Snare", "Closed_Hat", "Hat_Rolls", "Open_Hat")
BASS = ("808_Bass", "808_Slides")
OTHER = ("Bells", "Pads")


@pytest.fixture(scope="module")
def beat():
    return make_beat()


def total(stems, names):
    return sum(stems[name] for name in names)


@pytest.fixture
def basic(monkeypatch):
    """Demucs downloads a model, so tests never use it."""
    monkeypatch.setattr(separate, "engine", lambda: "basic")


def test_transform_is_lossless(beat):
    signal = beat[0]["Pads"][0]
    back = audio.istft(audio.stft(signal, 1024, 256), 1024, 256, len(signal))
    assert np.abs(back - signal).max() < 1e-5


@pytest.mark.parametrize("lead", [0.0, 0.31, 1.2])
def test_finds_tempo_and_bar_one(lead):
    stems, _ = make_beat(lead=lead)
    grid = timing.find_grid(sum(stems.values()))
    assert grid.bpm == BPM
    assert grid.downbeat == pytest.approx(lead, abs=0.012)


def test_finds_key():
    minor = np.zeros(12)
    minor[[9, 11, 0, 2, 4, 5, 7]] = [5, 1, 3, 1, 4, 1, 1]
    assert timing.find_key(minor)[0] == "A minor"
    assert timing.relative("A minor") == "C major"
    assert timing.relative("Eb major") == "C minor"


def test_splits_drums(beat):
    stems, truth = beat
    kit = total(stems, DRUMS)
    found = drums.split_drums(kit)
    np.testing.assert_allclose(sum(part for part, _ in found.values()), kit, atol=1e-4)
    # name: least accuracy of the hits, least cleanness of the sound in dB
    for name, (hits, clean) in {"Kick": (0.99, 25), "Snare": (0.99, 12), "Hat_Rolls": (0.9, 8),
                                "Open_Hat": (0.99, 5), "Closed_Hat": (0.85, 3)}.items():
        part, played = found[name]
        assert onset_score(truth[name], [(t, 0) for t in played.times]) >= hits, name
        assert sdr(stems[name], part) >= clean, name


def test_splits_bass_and_slides(beat):
    stems, truth = beat
    found = tonal.split_bass(total(stems, BASS))
    held, moving = found["808_Bass"], found["808_Slides"]
    assert sdr(stems["808_Bass"], held[0]) > 25
    assert sdr(stems["808_Slides"], moving[0]) > 25
    assert onset_score(truth["808_Bass"], [(n.start, n.pitch) for n in held[1]]) == 1
    assert [n.pitch for n in moving[1]] == [p for _, p in truth["808_Slides"]]
    assert [n.slide for n in moving[1]] == [False, True] * 3


def test_splits_bells_from_pads(beat):
    stems, truth = beat
    found = tonal.split_other(total(stems, OTHER))
    assert sdr(stems["Bells"], found["Bells_Plucks"]) > 9
    assert sdr(stems["Pads"], found["Pads_Strings"]) > 9
    played = [(n.start, n.pitch) for n in notes.transcribe(found["Bells_Plucks"])]
    assert onset_score(truth["Bells"], played) > 0.9


@pytest.fixture
def mp3(tmp_path, beat):
    audio.write_wav(tmp_path / "beat.wav", sum(beat[0].values()) * 0.9)
    path = tmp_path / "beat.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-i", tmp_path / "beat.wav", "-b:a", "192k", path],
                   check=True)
    return path


def test_delivers_what_was_asked_for(basic, mp3, tmp_path):
    stages = []
    result, summary = pipeline.rebuild(
        mp3, "Beat <1> & co", None, tmp_path, lambda stage, percent: stages.append((stage, percent))
    )
    assert [p for _, p in stages] == sorted(p for _, p in stages)
    assert {s for s, _ in stages} == set(rebuilds.STAGES)
    assert result.filename == "Beat_1_co_BandLab.zip"
    assert summary["bpm"] == BPM
    assert all(check["passed"] for check in summary["checks"])

    with zipfile.ZipFile(result.path) as archive:
        names = archive.namelist()
        assert {n.split("/")[0] for n in names} == {
            "01_Stems", "02_Sampler", "03_MIDI", "Track_Map.svg", "START_HERE.txt"
        }
        stems = [n for n in names if n.startswith("01_Stems/")]
        assert 5 <= len(stems) <= 16
        assert 1 <= sum(n.startswith("02_Sampler/") for n in names) <= 16
        assert "Beat &lt;1&gt; &amp; co" in archive.read("Track_Map.svg").decode()
        guide = archive.read("START_HERE.txt").decode()
        assert "140 BPM" in guide and "Demucs wasn't installed" in guide
        midi = mido.MidiFile(file=io.BytesIO(archive.read("03_MIDI/Beat_1_co.mid")))
    tempo = next(m.tempo for m in midi.tracks[0] if m.type == "set_tempo")
    assert mido.tempo2bpm(tempo) == pytest.approx(BPM, abs=0.001)
    assert midi.length == pytest.approx(summary["duration"], abs=0.05)
    assert {"Kick", "Snare", "808_Bass"} <= {t.name for t in midi.tracks}


def test_tempo_can_be_set(beat):
    assert timing.find_grid(sum(beat[0].values()), bpm=70).bpm == 70


@pytest.mark.parametrize("content", [b"not audio", b""])
def test_rejects_files_that_are_not_audio(tmp_path, content):
    (tmp_path / "x").write_bytes(content)
    with pytest.raises(ConverterError) as error:
        audio.decode(tmp_path / "x", 60)
    assert error.value.code == "bad_audio"


def test_rejects_long_and_silent_files(tmp_path):
    audio.write_wav(tmp_path / "x.wav", np.zeros((2, 3 * audio.RATE)))
    with pytest.raises(ConverterError, match="silent"):
        audio.decode(tmp_path / "x.wav", 60)
    with pytest.raises(ConverterError, match="longer"):
        audio.decode(tmp_path / "x.wav", 2)


@pytest.mark.parametrize("kind", ["noise", "tone", "clicks"])
def test_survives_tracks_that_are_not_beats(basic, tmp_path, kind):
    count = 6 * audio.RATE
    t = np.arange(count) / audio.RATE
    signal = {
        "noise": np.random.default_rng(1).standard_normal(count) * 0.1,
        "tone": 0.3 * np.sin(2 * np.pi * 440 * t),
        "clicks": (np.arange(count) % (audio.RATE // 2) == 0) * 0.9,
    }[kind]
    audio.write_wav(tmp_path / "x.wav", np.stack([signal, signal]))
    result, _ = pipeline.rebuild(tmp_path / "x.wav", kind, None, tmp_path, lambda *_: None)
    assert result.path.is_file()


# --- API ---


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DOWNLOAD_DIR", tmp_path / "downloads")
    monkeypatch.setattr(main, "PROGRESS_INTERVAL_SECONDS", 0.01)
    store = rebuilds.create_store()
    monkeypatch.setattr(main, "rebuilds", store)
    main.limiter.reset()
    yield TestClient(main.app)
    store.shutdown()


def upload(client, content, **params):
    return client.post("/api/rebuilds", params={"name": "My Beat.mp3", "owned": True, **params},
                       content=content)


def wait(job_id):
    deadline = time.time() + 60
    while main.rebuilds.get(job_id).status not in ("done", "error"):
        assert time.time() < deadline
        time.sleep(0.02)
    return main.rebuilds.get(job_id)


def test_upload_to_download(basic, client, mp3):
    response = upload(client, mp3.read_bytes())
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    events = client.get(f"/api/rebuilds/{job_id}/progress").text
    assert '"status":"done"' in events
    summary = client.get(f"/api/rebuilds/{job_id}").json()
    assert summary["title"] == "My Beat" and summary["bpm"] == BPM
    file = client.get(f"/api/rebuilds/{job_id}/file")
    assert file.headers["content-type"] == "application/zip"
    assert "My_Beat_BandLab.zip" in file.headers["content-disposition"]
    assert zipfile.ZipFile(io.BytesIO(file.content)).testzip() is None
    folder = main.rebuilds.get(job_id).directory
    assert [p.name for p in folder.iterdir()] == ["rebuild.zip"]
    assert client.delete(f"/api/rebuilds/{job_id}").status_code == 204
    assert not folder.exists()


def test_upload_needs_ownership(client):
    response = upload(client, b"x", owned=False)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "not_owned"


def test_upload_limits(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 0)
    assert upload(client, b"x").status_code == 413
    assert upload(client, b"").json()["error"]["code"] == "bad_audio"
    assert list(rebuilds.folder().iterdir()) == []


def test_bad_audio_and_unfinished_jobs(client):
    job = wait(upload(client, b"not audio").json()["job_id"])
    assert job.error.code == "bad_audio"
    assert client.get(f"/api/rebuilds/{job.id}/file").status_code == 409
    assert client.get("/api/rebuilds/nope").status_code == 404


def test_title_never_becomes_a_path(client, monkeypatch):
    monkeypatch.setattr(pipeline, "rebuild", lambda *_: (_ for _ in ()).throw(
        ConverterError("bad_audio", "x")))
    job_id = upload(client, b"x", name="..\\..\\evil/../a b.mp3").json()["job_id"]
    assert main.rebuilds.get(job_id).title == "a b"
    assert pipeline._safe("../../etc/passwd") == "etc_passwd"


def test_cancel_removes_files(basic, client, mp3, monkeypatch):
    started = []

    def slow(mix, report):
        started.append(True)
        while True:
            report(0.1)
            time.sleep(0.01)

    monkeypatch.setattr(separate, "_basic", slow)
    first = upload(client, mp3.read_bytes()).json()["job_id"]
    waiting = upload(client, mp3.read_bytes()).json()["job_id"]
    while not started:
        time.sleep(0.01)
    client.delete(f"/api/rebuilds/{waiting}")
    client.delete(f"/api/rebuilds/{first}")
    deadline = time.time() + 5
    while any(rebuilds.folder().iterdir()) and time.time() < deadline:
        time.sleep(0.02)
    assert not any(rebuilds.folder().iterdir())
