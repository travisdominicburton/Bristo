"""Audio in and out, and the few transforms everything else is built on.

Audio is always a float32 array of shape (2, samples) at 44.1 kHz.
"""

import subprocess
import wave
from pathlib import Path

import numpy as np
from scipy import fft

from services.downloader import ConverterError

RATE = 44100
EPS = 1e-10


def decode(path: Path, max_seconds: float) -> np.ndarray:
    """Read any audio file FFmpeg understands."""
    command = [
        "ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
        "-i", str(path), "-map", "0:a:0", "-t", str(max_seconds + 1),
        "-f", "f32le", "-ac", "2", "-ar", str(RATE), "pipe:1",
    ]
    try:
        run = subprocess.run(command, capture_output=True)
    except FileNotFoundError:
        raise ConverterError("ffmpeg", "FFmpeg is missing. Install it and restart.") from None
    audio = np.frombuffer(run.stdout, dtype="<f4").reshape(-1, 2).T.copy()
    if run.returncode or audio.shape[1] < RATE:
        raise ConverterError("bad_audio", "This file isn't audio that can be read, or it's too short.")
    if audio.shape[1] > max_seconds * RATE:
        raise ConverterError(
            "too_long", f"This track is longer than {max_seconds / 60:g} minutes."
        )
    audio = np.nan_to_num(audio)
    if rms(audio) < 1e-4:
        raise ConverterError("bad_audio", "This file is silent.")
    return audio


def write_wav(path: Path, audio: np.ndarray) -> None:
    pcm = np.clip(np.rint(audio * 32767), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm.T.tobytes())


def read_wav(source) -> tuple[np.ndarray, dict]:
    with wave.open(source, "rb") as wav:
        info = {"rate": wav.getframerate(), "bits": wav.getsampwidth() * 8,
                "channels": wav.getnchannels(), "samples": wav.getnframes()}
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    return pcm.reshape(-1, info["channels"]).T.astype(np.float32) / 32767, info


def rms(audio: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64)))) if audio.size else 0.0


def db(value: float) -> float:
    return 20 * float(np.log10(max(value, EPS)))


def _window(size: int) -> np.ndarray:
    return np.sin(np.pi * (np.arange(size) + 0.5) / size).astype(np.float32)


def stft(signal: np.ndarray, size: int, hop: int) -> np.ndarray:
    """Spectrum of one channel, shape (bins, frames). Frame t is centred on sample t * hop."""
    padded = np.pad(signal, (size // 2, size))
    count = len(signal) // hop + 2
    frames = np.lib.stride_tricks.sliding_window_view(padded, size)[::hop][:count]
    return fft.rfft(frames * _window(size), axis=1, workers=-1).astype(np.complex64).T


def istft(spectrum: np.ndarray, size: int, hop: int, length: int) -> np.ndarray:
    """Undo stft(). Spectra that add up to the original give signals that do too."""
    window = _window(size)
    frames = fft.irfft(spectrum.T, size, axis=1, workers=-1).astype(np.float32) * window
    out = np.zeros(frames.shape[0] * hop + size, dtype=np.float32)
    # Every sample is covered by size/hop frames, except near the edges.
    cover = np.zeros_like(out)
    # Frames size/hop apart don't overlap, so each such group can be added in one go.
    step = size // hop
    for first in range(step):
        group = frames[first::step]
        span = slice(first * hop, first * hop + group.size)
        out[span] += group.ravel()
        cover[span] += np.tile(window**2, len(group))
    span = slice(size // 2, size // 2 + length)
    return out[span] / cover[span]


def split_by_masks(audio: np.ndarray, masks: list[np.ndarray], size: int, hop: int) -> list[np.ndarray]:
    """Share audio out between masks. The last part takes the remainder, so nothing is lost."""
    parts = [np.empty_like(audio) for _ in masks]
    for channel, signal in enumerate(audio):
        spectrum = stft(signal, size, hop)
        rest = signal.copy()
        for part, mask in zip(parts[:-1], masks[:-1]):
            part[channel] = istft(spectrum * mask, size, hop, len(signal))
            rest -= part[channel]
        parts[-1][channel] = rest
    return parts


def magnitude(audio: np.ndarray, size: int, hop: int) -> np.ndarray:
    """Loudness spectrum of both channels together, so out-of-phase sound isn't lost."""
    left, right = (np.abs(stft(signal, size, hop)) for signal in audio)
    return np.sqrt((left**2 + right**2) / 2)


def frequencies(size: int) -> np.ndarray:
    return np.arange(size // 2 + 1) * RATE / size


def envelope(audio: np.ndarray, hop: int) -> np.ndarray:
    """RMS of each block of `hop` samples."""
    count = audio.shape[1] // hop
    blocks = audio[:, :count * hop].reshape(2, count, hop)
    return np.sqrt(np.mean(blocks**2, axis=(0, 2)) + EPS**2)


def gate(length: int, spans: list[tuple[int, int]], fade: int) -> np.ndarray:
    """1 inside the spans and 0 outside, with short fades around the edges."""
    gain = np.zeros(length, dtype=np.float32)
    ramp = np.linspace(0, 1, fade, endpoint=False, dtype=np.float32)
    for start, end in spans:
        start, end = max(0, start), min(length, end)
        if end <= start:
            continue
        gain[start:end] = 1
        lead = gain[max(0, start - fade):start]
        np.maximum(lead, ramp[len(ramp) - len(lead):], out=lead)
        tail = gain[end:end + fade]
        np.maximum(tail, ramp[::-1][:len(tail)], out=tail)
    return gain
