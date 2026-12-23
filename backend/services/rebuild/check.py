"""Check the finished ZIP itself: open every file in it and compare it with the original."""

import io
import zipfile
from pathlib import Path

import mido
import numpy as np

from services.rebuild.audio import EPS, RATE, db, magnitude, read_wav, rms


def overlap(stems: dict[str, np.ndarray]) -> dict[str, tuple[float, str]]:
    """How much of each stem sits right under a much louder stem, and which one.

    That is where bleed hides. Sounds that really do share a pitch and moment count too, so this
    is a warning sign and not a measurement of bleed.
    """
    spectra = {name: magnitude(audio, 2048, 1024) ** 2 for name, audio in stems.items()}
    result = {}
    for name, own in spectra.items():
        total = own.sum() + EPS
        under = {other: float(own[power > 16 * own].sum() / total)
                 for other, power in spectra.items() if other != name}
        if not under:
            result[name] = (0.0, "")
            continue
        covered = np.zeros(own.shape, dtype=bool)
        for other, power in spectra.items():
            if other != name:
                covered |= power > 16 * own
        result[name] = (float(own[covered].sum() / total), max(under, key=under.get))
    return result


def verify(path: Path, original: np.ndarray, gain: float) -> tuple[list[dict], float]:
    """Return a list of {name, passed, detail} and how far the stems' sum is from the original."""
    checks = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        stems = [n for n in names if n.startswith("01_Stems/")]
        samples = [n for n in names if n.startswith("02_Sampler/")]
        total = np.zeros_like(original)
        lengths, formats, silent = set(), set(), []
        for name in stems:
            audio, info = read_wav(io.BytesIO(archive.read(name)))
            lengths.add(info["samples"])
            formats.add((info["rate"], info["bits"], info["channels"]))
            if rms(audio) < 1e-5:
                silent.append(name)
            if audio.shape == total.shape:
                total += audio
        for name in samples:
            audio, info = read_wav(io.BytesIO(archive.read(name)))
            formats.add((info["rate"], info["bits"], info["channels"]))
            if rms(audio) < 1e-5:
                silent.append(name)

        add("Format", formats == {(RATE, 16, 2)}, "Every WAV is 44.1 kHz, 16-bit, stereo")
        add("Length", lengths == {original.shape[1]},
            f"All {len(stems)} stems are exactly {original.shape[1] / RATE:.3f} seconds")
        add("Not silent", not silent, "Every stem and sample has sound in it")

        difference = db(rms(total / gain - original) / (rms(original) + EPS))
        add("Stems add up", difference < -40,
            f"Played together, the stems differ from your track by {difference:.0f} dB")
        lag = _lag(total.mean(axis=0), original.mean(axis=0))
        add("In sync", lag == 0, "The stems line up with your track to the sample" if lag == 0
            else f"The stems are {lag} samples off")

        midi = mido.MidiFile(file=io.BytesIO(archive.read(
            next(n for n in names if n.startswith("03_MIDI/")))))
        count = sum(1 for track in midi.tracks for m in track if m.type == "note_on" and m.velocity)
        add("MIDI has notes", count > 0, f"{len(midi.tracks) - 1} instrument tracks, {count} notes")
        add("ZIP is intact", archive.testzip() is None, f"All {len(names)} files read back correctly")
    return checks, difference


def _lag(a: np.ndarray, b: np.ndarray) -> int:
    size = min(len(a), 30 * RATE)
    start = (len(a) - size) // 2
    a, b = a[start:start + size], b[start:start + size]
    match = np.fft.irfft(np.fft.rfft(a, 2 * size) * np.fft.rfft(b, 2 * size).conj())
    lag = int(np.argmax(match))
    return lag - 2 * size if lag > size else lag
