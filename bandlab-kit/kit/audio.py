"""Shared audio helpers. Audio is float32 shaped (samples, 2) at 44.1 kHz."""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy import signal

SR = 44100


class KitError(Exception):
    """A problem worth showing to the user as it is."""


@dataclass
class Note:
    start: float  # seconds
    end: float
    pitch: int
    level: float  # linear amplitude, turned into velocity later
    bend: list = field(default_factory=list)  # (seconds, semitones from pitch)


@dataclass
class Track:
    name: str
    family: str  # drums, bass, melodic, fx
    audio: np.ndarray
    notes: list = field(default_factory=list)
    drum_note: int | None = None
    program: int = 0
    about: str = ""


def db(x):
    return 20 * np.log10(np.maximum(np.abs(x), 1e-9))


def rms(x) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0


def decode(path: Path) -> np.ndarray:
    run = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0",
         "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"],
        capture_output=True,
    )
    audio = np.frombuffer(run.stdout, "<f4").reshape(-1, 2).copy()
    if run.returncode or not len(audio):
        raise KitError("This file couldn't be read as audio.")
    return audio


def frame_rms(x: np.ndarray, size: int, hop: int) -> np.ndarray:
    """RMS of windows centred on each hop."""
    power = np.square(x, dtype=np.float64)
    if power.ndim == 2:
        power = power.mean(1)
    total = np.concatenate([[0.0], np.cumsum(power)])
    centres = np.arange(0, len(x), hop)
    low = np.clip(centres - size // 2, 0, len(x))
    high = np.clip(centres + size - size // 2, 0, len(x))
    return np.sqrt(np.maximum(total[high] - total[low], 0) / np.maximum(high - low, 1))


def loudness(x: np.ndarray) -> float:
    """Level of the loud parts, in dB. Ignores silence, so sparse parts count fairly."""
    return float(db(np.percentile(frame_rms(x, 2205, 1102), 99.5)))


def stft(x: np.ndarray, size: int = 4096) -> np.ndarray:
    """(2, bins, frames)"""
    return signal.stft(x.T, SR, nperseg=size, noverlap=size * 3 // 4)[2].astype(np.complex64)


def istft(z: np.ndarray, length: int, size: int = 4096) -> np.ndarray:
    y = signal.istft(z, SR, nperseg=size, noverlap=size * 3 // 4)[1].T
    y = y[:length]
    return np.pad(y, ((0, length - len(y)), (0, 0))).astype(np.float32)


def share_residual(parent: np.ndarray, parts: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Hand whatever a model lost back to the parts, bin by bin, so they add up to the parent."""
    residual = stft(parent - sum(parts.values()))
    power = {k: np.abs(stft(v)) ** 2 + 1e-12 for k, v in parts.items()}
    total = sum(power.values())
    out = {k: v + istft(residual * (power[k] / total), len(parent)) for k, v in parts.items()}
    biggest = max(out, key=lambda k: rms(out[k]))
    out[biggest] = out[biggest] + (parent - sum(out.values()))
    return out


def shift(x: np.ndarray, start: int, length: int) -> np.ndarray:
    """Read length samples from start. Outside the audio is silence."""
    before = max(0, -start)
    body = x[max(0, start):max(0, start + length)]
    return np.pad(body, ((before, max(0, length - before - len(body))), (0, 0)))[:length]
