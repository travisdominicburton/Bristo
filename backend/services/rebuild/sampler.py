"""Choose up to 16 sounds for BandLab's Sampler: single drums, 808 notes and melody loops."""

from dataclasses import dataclass

import numpy as np

from services.rebuild.audio import EPS, RATE, envelope, rms
from services.rebuild.drums import KIT, Hits
from services.rebuild.notes import Note
from services.rebuild.timing import NAMES, Grid

PADS = 16
KIT_SECONDS = 58  # BandLab allows a minute of audio per kit


@dataclass
class Sample:
    name: str
    audio: np.ndarray


def note_name(pitch: int) -> str:
    return f"{NAMES[pitch % 12].replace('#', 's')}{pitch // 12 - 1}"  # no "#" in file names


def choose_samples(stems: dict[str, np.ndarray], played: dict[str, Hits | list[Note]],
                   grid: Grid) -> list[Sample]:
    drums, bass, loops, singles = [], [], [], []
    for name, audio in stems.items():
        content = played.get(name)
        if name in KIT:
            # Rolls use the closed hat, so they don't need a pad of their own.
            if isinstance(content, Hits) and len(content.times) and name != "Hat_Rolls":
                drums.append(_best_hit(name, audio, content))
        elif name.startswith("808"):
            bass += _best_notes(name, audio, content or [], 3 if name == "808_Bass" else 1)
        else:
            loops.append(_best_loop(name, audio, grid))
            singles += _best_notes(name, audio, content or [], 1)
    picked: list[Sample] = []
    seconds = 0.0
    for sample in [*drums, *bass, *loops, *singles]:
        if sample is None or rms(sample.audio) < 1e-4:
            continue
        length = sample.audio.shape[1] / RATE
        if len(picked) < PADS and seconds + length <= KIT_SECONDS:
            picked.append(sample)
            seconds += length
    return picked


def _cut(audio: np.ndarray, start: float, end: float) -> np.ndarray:
    """Copy a sound, drop the silence after it, and fade the edges so it doesn't click."""
    first = max(0, int((start - 0.002) * RATE))
    piece = audio[:, first:int(end * RATE)].copy()
    if piece.shape[1] < 64:
        return piece[:, :0]
    level = np.abs(piece).max(axis=0)
    audible = np.flatnonzero(level > 0.003 * level.max() + EPS)
    if len(audible):
        piece = piece[:, :audible[-1] + 1]
    _fade(piece, 44, min(441, piece.shape[1] // 4))
    return piece


def _fade(piece: np.ndarray, start: int, end: int) -> None:
    piece[:, :start] *= np.linspace(0, 1, start, dtype=np.float32)[:piece.shape[1]]
    if end:
        piece[:, -end:] *= np.linspace(1, 0, end, dtype=np.float32)


def _best_hit(name: str, audio: np.ndarray, hits: Hits) -> Sample:
    # Mostly how alone the hit is, then how hard it was played.
    best = int(np.argmax(hits.clean + 0.3 * hits.velocities / 127))
    start = hits.times[best]
    later = hits.times[hits.times > start + 0.02]
    end = min(start + KIT[name][0], later[0] - 0.005 if len(later) else np.inf)
    return Sample(name, _cut(audio, start, end))


def _best_notes(name: str, audio: np.ndarray, notes: list[Note], count: int) -> list[Sample]:
    """The longest clear notes, each at a different pitch. A slide keeps its whole phrase."""
    options: dict[int, tuple[float, float, float]] = {}
    i = 0
    while i < len(notes):
        last = i
        while name == "808_Slides" and last + 1 < len(notes) and notes[last + 1].slide:
            last += 1
        first = notes[i]
        following = next((n.start for n in notes[last + 1:] if n.start > first.start + 0.02), np.inf)
        overlaps = sum(1 for n in notes if n is not first and n.start < first.end and n.end > first.start)
        end = min(notes[last].end + 0.15, following - 0.005, first.start + 4)
        score = min(1.5, end - first.start) * first.velocity / (1 + overlaps * (name[:3] != "808"))
        if score > options.get(first.pitch, (0,))[0]:
            options[first.pitch] = (score, first.start, end)
        i = last + 1
    best = sorted(options.items(), key=lambda item: -item[1][0])[:count]
    label = {"808_Bass": "808", "808_Slides": "808_Slide"}.get(name, name)
    return [Sample(f"{label}_{note_name(p)}", _cut(audio, a, b)) for p, (_, a, b) in sorted(best)]


def _best_loop(name: str, audio: np.ndarray, grid: Grid, bars: int = 2) -> Sample | None:
    size = int(round(bars * grid.bar * RATE))
    starts = np.arange(0, audio.shape[1] - size + 1, grid.bar * RATE).astype(int)
    if not len(starts):
        return None
    level = envelope(audio, 1024)
    energy = [np.mean(level[s // 1024:(s + size) // 1024]) for s in starts]
    # The first of the full-sounding ones, so it starts where a phrase does.
    start = starts[int(np.argmax(np.array(energy) >= 0.9 * max(energy)))]
    piece = audio[:, start:start + size].copy()
    _fade(piece, 64, 64)
    return Sample(f"{name}_Loop_{bars}_Bars", piece)
