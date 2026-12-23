"""Turn stems into notes: Basic Pitch for chords and melodies, a pitch tracker for 808s."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import resample_poly

from services.rebuild.audio import EPS, RATE, envelope, stft

MODEL = Path(__file__).parent / "basic_pitch" / "nmp.onnx"


@dataclass
class Note:
    start: float  # seconds
    end: float
    pitch: int  # MIDI
    velocity: int
    slide: bool = False  # glides in from the note before it


# --- Chords and melodies: Spotify's Basic Pitch model (see basic_pitch/NOTICE) ---

PITCH_RATE = 22050
PITCH_HOP = 256
WINDOW = 43844
EDGE = 15  # frames dropped at each side of a window, where the model sees too little
KEEP = 141  # frames kept per window; windows are exactly this far apart
LOWEST = 21


@lru_cache(maxsize=1)
def _session():
    import onnxruntime

    return onnxruntime.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])


def transcribe(audio: np.ndarray) -> list[Note]:
    mono = resample_poly(audio.mean(axis=0), 1, 2).astype(np.float32)
    # The model expects normal listening levels; quiet stems would come out empty.
    mono *= 0.7 / (np.abs(mono).max() + EPS)
    frames = len(mono) // PITCH_HOP + 1
    padded = np.pad(mono, (EDGE * PITCH_HOP, WINDOW))
    starts = range(0, frames, KEEP)
    windows = np.stack([padded[s * PITCH_HOP:s * PITCH_HOP + WINDOW] for s in starts])[..., None]
    session = _session()
    name = session.get_inputs()[0].name
    wanted = ["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"]
    chunks = [session.run(wanted, {name: windows[i:i + 16]}) for i in range(0, len(windows), 16)]
    held, struck = (
        np.concatenate([chunk[k] for chunk in chunks])[:, EDGE:EDGE + KEEP].reshape(-1, 88)[:frames]
        for k in (0, 1)
    )
    notes = _pick_notes(held, struck, envelope(np.stack([mono, mono]), PITCH_HOP))
    return _drop_ghosts(notes, np.abs(stft(mono, GHOST_SIZE, PITCH_HOP)))


def _pick_notes(held, struck, level, strike=0.5, hold=0.3, shortest=8, patience=8) -> list[Note]:
    count = len(held)
    left = held.copy()
    before, after = np.roll(struck, 1, axis=0), np.roll(struck, -1, axis=0)
    peaks = np.argwhere((struck >= strike) & (struck >= before) & (struck > after))
    notes = []
    loudest = np.percentile(level, 99) + EPS
    for start, key in peaks[::-1]:  # last first, so an earlier note stops at the next strike
        end, quiet = start + 1, 0
        while end < count and quiet < patience:
            quiet = quiet + 1 if left[end, key] < hold else 0
            end += 1
        end -= quiet
        if end - start < shortest:
            continue
        left[start:end, max(0, key - 1):key + 2] = 0
        loudness = level[start:start + 8].max() / loudest if start < len(level) else 0
        strength = float(held[start:end, key].mean())
        velocity = int(np.clip(40 + 60 * loudness**0.5 * min(1, strength / 0.6), 1, 127))
        scale = PITCH_HOP / PITCH_RATE
        notes.append(Note(start * scale, end * scale, int(key) + LOWEST, velocity))
    return sorted(notes, key=lambda n: (n.start, n.pitch))


GHOST_SIZE = 4096


def _drop_ghosts(notes: list[Note], spectrum: np.ndarray) -> list[Note]:
    """Remove two things that aren't new notes.

    One is a note still ringing when another is struck. The other is an overtone, which looks
    like a quieter note one or two octaves (or an octave and a fifth) above a real one.
    """
    frames = spectrum.shape[1]

    def loudness(pitch: int, first: float, last: float) -> float:
        hz = 440 * 2 ** ((pitch - 69) / 12)
        bin_ = int(round(hz * GHOST_SIZE / PITCH_RATE))
        a, b = (int(np.clip(t * PITCH_RATE / PITCH_HOP, 0, frames - 1)) for t in (first, last))
        return float(spectrum[max(0, bin_ - 1):bin_ + 2, a:b + 1].max(axis=0).mean())

    strengths = [loudness(n.pitch, n.start + 0.06, n.start + 0.12) for n in notes]
    kept: list[Note] = []
    latest: dict[int, Note] = {}
    for note, strength in zip(notes, strengths):
        previous = latest.get(note.pitch)
        if previous and note.start - previous.end < 0.1:
            before = loudness(note.pitch, note.start - 0.14, note.start - 0.08)
            if strength < 1.2 * before:
                previous.end = max(previous.end, note.end)
                continue
        overtone = any(
            abs(other.start - note.start) < 0.06
            and note.pitch - other.pitch in (12, 19, 24, 28)
            and strength < 0.6 * other_strength
            for other, other_strength in zip(notes, strengths)
        )
        if overtone:
            continue
        kept.append(note)
        latest[note.pitch] = note
    return kept


# --- 808s and bass: one note at a time, and slides matter ---

BASS_RATE = 5512.5
BASS_WINDOW = 768
BASS_HOP = 55  # about 10 ms


def track_pitch(audio: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pitch (MIDI, fractional), certainty (0 to 1) and loudness every 10 ms (YIN)."""
    mono = resample_poly(audio.mean(axis=0), 1, 8).astype(np.float32)
    count = max(1, len(mono) // BASS_HOP)
    padded = np.pad(mono, (BASS_WINDOW // 2, 2 * BASS_WINDOW))
    frames = np.lib.stride_tricks.sliding_window_view(padded, BASS_WINDOW)[::BASS_HOP][:count]
    longest, shortest = int(BASS_RATE / 27), int(BASS_RATE / 260)
    half = BASS_WINDOW - longest
    size = 2 * BASS_WINDOW
    spectrum = np.fft.rfft(frames, size)
    head = np.fft.rfft(frames[:, :half], size)
    match = np.fft.irfft(spectrum * head.conj(), size)[:, :longest]
    power = np.pad(np.cumsum(frames.astype(np.float64) ** 2, axis=1), ((0, 0), (1, 0)))
    lagged = power[:, half:half + longest] - power[:, :longest]
    difference = lagged[:, :1] + lagged - 2 * match
    lags = np.arange(longest)
    running = np.cumsum(difference[:, 1:], axis=1)
    normal = np.ones_like(difference)
    normal[:, 1:] = difference[:, 1:] * lags[1:] / (running + EPS)

    pitch, certainty = np.zeros(count), np.zeros(count)
    for i, row in enumerate(normal):
        search = row[shortest:]
        under = np.flatnonzero(search < 0.15)
        lag = int(under[0]) if len(under) else int(np.argmin(search))
        while lag + 1 < len(search) and search[lag + 1] < search[lag]:
            lag += 1
        certainty[i] = 1 - min(1, search[lag])
        lag += shortest
        if 0 < lag < longest - 1:
            a, b, c = row[lag - 1:lag + 2]
            curve = a - 2 * b + c
            if curve > EPS:  # flat in silence, where there is nothing to refine
                lag += float(np.clip(0.5 * (a - c) / curve, -0.5, 0.5))
        pitch[i] = 69 + 12 * np.log2(BASS_RATE / lag / 440)
    level = np.sqrt((frames**2).mean(axis=1))
    return median_filter(pitch, 5), certainty, level


def bass_notes(audio: np.ndarray) -> list[Note]:
    pitch, certainty, _ = track_pitch(audio)
    seconds = BASS_HOP / BASS_RATE
    block = RATE // 100
    level = envelope(audio, block)  # 10 ms, sharper than the pitch window
    level = np.interp(np.arange(len(pitch)) * seconds, np.arange(len(level)) / 100, level)
    loudest = np.percentile(level, 98)
    if loudest < 1e-4:
        return []
    playing = (certainty > 0.6) & (level > 0.1 * loudest)
    # A new strike: clearly louder than a moment ago.
    past = np.pad(level, (5, 0))[:len(level)]
    rise = level / (past + 0.05 * loudest)
    strike = (rise > 1.5) & (rise == np.array([rise[max(0, i - 5):i + 6].max() for i in range(len(rise))]))

    notes: list[Note] = []
    i, count = 0, len(pitch)
    while i < count:
        if not playing[i]:
            i += 1
            continue
        # Follow one held pitch until it stops, is struck again, or moves away.
        start, base = i, None
        end = i
        while end < count and playing[end]:
            if end > start + 6 and strike[end]:
                break
            window = pitch[start:end + 1]
            base = float(np.median(window[-12:] if len(window) > 12 else window))
            ahead = pitch[end:end + 4]
            if end - start > 4 and np.all(np.abs(ahead - base) > 0.6):
                break
            end += 1
        if end - start >= 5:
            struck = strike[max(0, start - 4):start + 5].any()
            joined = bool(notes) and start * seconds - notes[-1].end < 0.25
            key = int(round(float(np.median(pitch[start:end]))))
            glide = joined and not struck and 1 <= abs(key - notes[-1].pitch) <= 12
            loudness = level[start:start + 10].max() / loudest
            notes.append(Note(start * seconds, end * seconds, key,
                              int(np.clip(112 * loudness**0.5, 1, 127)), glide))
        i = max(end, start + 1)
    return _join_glides(notes)


def _join_glides(notes: list[Note]) -> list[Note]:
    """A glide passes through the pitches in between; keep only where it starts and lands."""
    out: list[Note] = []
    for i, note in enumerate(notes):
        passing = (
            note.slide and note.end - note.start < 0.09
            and i + 1 < len(notes) and notes[i + 1].slide
        )
        if passing:
            continue
        if note.slide and out:
            out[-1].end = max(out[-1].end, note.start)
        out.append(note)
    return out


def chroma(notes: list[Note], weight: float = 1.0) -> np.ndarray:
    out = np.zeros(12)
    for note in notes:
        out[note.pitch % 12] += weight * (note.end - note.start) * note.velocity
    return out
