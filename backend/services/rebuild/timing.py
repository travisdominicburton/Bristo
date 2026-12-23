"""Tempo, where bar 1 starts, and the musical key."""

from dataclasses import dataclass

import numpy as np

from services.rebuild.audio import EPS, RATE, envelope, frequencies, magnitude

SIZE, HOP = 1024, 256
FPS = RATE / HOP
SLOWEST, FASTEST = 90, 180  # one octave, so a beat never has two valid answers
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


@dataclass(frozen=True)
class Grid:
    bpm: float
    downbeat: float  # seconds from the start of the file to a bar line; below one bar

    @property
    def beat(self) -> float:
        return 60 / self.bpm

    @property
    def bar(self) -> float:
        return 4 * self.beat


def flux(spectrum: np.ndarray, hz: np.ndarray, low: float, high: float) -> np.ndarray:
    """How much a frequency range gets louder from one frame to the next."""
    band = np.log1p(100 * spectrum[(hz >= low) & (hz < high)])
    # Compare with two frames back: windows overlap, so one frame hides part of the rise.
    rise = np.maximum(band[:, 2:] - band[:, :-2], 0).mean(axis=0)
    return np.pad(rise, (1, 1))


def find_grid(mix: np.ndarray, bpm: float | None = None) -> Grid:
    spectrum = magnitude(mix, SIZE, HOP)
    spectrum /= spectrum.max() + EPS
    hz = frequencies(SIZE)
    low = flux(spectrum, hz, 30, 160)
    mid = flux(spectrum, hz, 300, 5000)
    high = flux(spectrum, hz, 6000, 16000)
    bands = [band / (band.std() + EPS) for band in (low, mid, high)]
    onsets = sum(bands)
    bpm = bpm or _tempo(onsets)
    return Grid(bpm, _downbeat(mix, bands, bpm))


def _strength(onsets: np.ndarray, bpms: np.ndarray, per_beat: int) -> np.ndarray:
    """How strongly the onsets repeat `per_beat` times a beat, at each tempo."""
    seconds = np.arange(len(onsets)) / FPS
    signal = onsets - onsets.mean()
    return np.array([
        abs(np.dot(signal, np.exp(-2j * np.pi * seconds * b / 60 * per_beat))) for b in bpms
    ])


def _tempo(onsets: np.ndarray) -> float:
    signal = onsets - onsets.mean()
    size = 2 * len(signal)
    match = np.fft.irfft(np.abs(np.fft.rfft(signal, size)) ** 2)[:len(signal)]
    match /= np.arange(len(signal), 0, -1)
    coarse = np.arange(SLOWEST, FASTEST, 0.25)
    score = np.zeros(len(coarse))
    # A real tempo also repeats after 2 and 4 beats, and after one and two bars.
    for beats, weight in ((0.5, 0.5), (1, 1), (2, 1), (4, 1), (8, 1), (16, 0.5)):
        lags = beats * 60 / coarse * FPS
        usable = lags < len(match) * 0.9
        score += weight * np.interp(lags, np.arange(len(match)), match) * usable
    best = coarse[int(np.argmax(score))]

    # A long track pins the tempo down to hundredths.
    fine = np.arange(best - 1.0, best + 1.0, 0.01)
    detail = sum(_strength(onsets, fine, n) for n in (1, 2, 4))
    exact = float(fine[int(np.argmax(detail))])
    # Producers type whole numbers. Accept one if it is within what the track can tell apart.
    seconds = len(onsets) / FPS
    for step in (1, 0.5):
        whole = round(exact / step) * step
        if abs(whole - exact) <= max(0.03, 4 / seconds):
            return float(whole)
    return round(exact, 2)


def _downbeat(mix: np.ndarray, bands: list[np.ndarray], bpm: float) -> float:
    beat = 60 / bpm * FPS
    low, mid, high = bands
    count = len(low)

    def at(band: np.ndarray, start: float, step: float) -> float:
        frames = np.arange(start, count - 1, step)
        return float(np.interp(frames, np.arange(count), band).mean()) if len(frames) else 0.0

    everything = low + mid + high
    phases = np.arange(0, beat, 0.5)
    phase = phases[int(np.argmax([
        at(everything, p, beat) + 0.5 * at(everything, p, beat / 2) for p in phases
    ]))]

    # Kicks open the bar, and the backbeat is on 3 (half-time) or on 2 and 4.
    level = envelope(mix, HOP)
    first_sound = int(np.argmax(level > level.max() * 0.02))
    scores = []
    for start in range(4):
        begin = phase + start * beat
        halftime = at(mid, begin + 2 * beat, 4 * beat)
        backbeat = (at(mid, begin + beat, 4 * beat) + at(mid, begin + 3 * beat, 4 * beat)) / 2
        score = at(low, begin, 4 * beat) - at(mid, begin, 4 * beat) + max(halftime, backbeat)
        # Exports nearly always start on bar 1.
        distance = abs((first_sound - begin + 2 * beat) % (4 * beat) - 2 * beat)
        scores.append(score + (4.0 if distance < 0.15 * beat else 0.0))
    downbeat = (phase + int(np.argmax(scores)) * beat) % (4 * beat)
    if 4 * beat - downbeat < 0.1 * beat:
        downbeat = 0.0
    # Rises are seen up to two frames before the sound itself peaks; the offset is measured.
    return max(0.0, float(downbeat / FPS))


MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def find_key(chroma: np.ndarray) -> tuple[str, bool, str]:
    """Best key for 12 pitch-class weights, whether that's a clear win, and the runner-up."""
    if chroma.sum() <= 0:
        return "Unknown", False, ""
    options = []
    for root in range(12):
        for profile, mode in ((MAJOR, "major"), (MINOR, "minor")):
            fit = np.corrcoef(np.roll(profile, root), chroma)[0, 1]
            options.append((float(np.nan_to_num(fit)), f"{NAMES[root]} {mode}"))
    options.sort(reverse=True)
    return options[0][1], options[0][0] - options[1][0] > 0.05, options[1][1]


def relative(key: str) -> str:
    """The major or minor key with the same notes, which is easily mistaken for this one."""
    root, _, mode = key.partition(" ")
    if not mode:
        return ""
    step, other = (3, "major") if mode == "minor" else (9, "minor")
    return f"{NAMES[(NAMES.index(root) + step) % 12]} {other}"
