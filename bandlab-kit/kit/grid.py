"""Tempo, first downbeat, key and sections."""

from dataclasses import dataclass

import numpy as np

from .audio import SR, db, frame_rms, rms

KEYS = {"major": ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"],
        "minor": ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B"]}
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class Grid:
    bpm: float
    first: float  # seconds into the upload where bar 1 starts; negative means added silence
    spread_ms: float  # typical distance between drum hits and the sixteenth grid
    drift_ms: float  # how far the hits wander from the grid between start and end

    @property
    def beat(self) -> float:
        return 60 / self.bpm

    @property
    def bar(self) -> float:
        return 240 / self.bpm


def onset_curve(x: np.ndarray, hop: int = 441) -> np.ndarray:
    level = np.maximum(db(frame_rms(x, 882, hop)), -70)
    top = np.percentile(level, 99.5)
    return np.maximum(np.diff(np.maximum(level, top - 40), prepend=level[0]), 0)


def find_tempo(curves: list[np.ndarray], fps: float = 100.0) -> float:
    curve = sum(c / (c.std() + 1e-9) for c in curves)
    curve = curve - curve.mean()
    size = 2 ** 20
    spectrum = np.abs(np.fft.rfft(curve, size))
    hz = np.arange(len(spectrum)) * fps / size

    def score(bpm):
        f = np.asarray(bpm) / 60
        parts = [(0.25, .5), (0.5, .8), (1, 1), (2, 1), (4, .8)]
        return sum(w * np.interp(f * h, hz, spectrum) for h, w in parts)

    bpms = np.arange(70, 180, 0.01)
    prior = np.exp(-0.5 * (np.log2(bpms / 120) / 0.55) ** 2)
    best = float(bpms[np.argmax(score(bpms) * prior)])
    fine = np.arange(best - 0.5, best + 0.5, 0.002)
    best = float(fine[np.argmax(score(fine))])
    # Producers nearly always use whole or half tempos. Snap when the audio agrees.
    for step in (1.0, 0.5):
        near = round(best / step) * step
        if abs(near - best) < 0.15 and score(near) >= 0.97 * score(best):
            return near
    return round(best, 2)


def fit_grid(drums: dict, tonal: np.ndarray, length: float, bpm=None, first=None) -> Grid:
    """drums maps kick, snare, hats to (audio, hit times)."""
    curves = [onset_curve(a) for a, _ in drums.values() if rms(a) > 1e-4]
    if not curves:
        curves = [onset_curve(tonal)]
    hits = np.sort(np.concatenate([t for _, t in drums.values()] or [np.zeros(0)]))
    combined = sum(c / (c.std() + 1e-9) for c in curves)
    kick = onset_curve(drums["kick"][0]) if "kick" in drums else combined
    snare = onset_curve(drums["snare"][0]) if "snare" in drums else combined
    change = harmony_change(tonal)

    def at(curve, start, period):
        # Mean onset strength close to a set of regularly spaced times.
        t = np.arange(start, length - 0.05, period)
        i = np.clip((t * 100).round().astype(int), 2, len(curve) - 4)
        near = np.max([curve[i + k] for k in (-2, -1, 0, 1, 2, 3)], axis=0)
        return near.mean() / (curve.mean() + 1e-9) if len(t) else 0

    def downbeat(tempo):
        """Best (score, start of bar 1) at this tempo."""
        beat, step = 60 / tempo, 15 / tempo
        # Phase of the sixteenth grid, from the hits themselves when there are enough.
        if len(hits) >= 16:
            turn = np.angle(np.mean(np.exp(2j * np.pi * hits / step)))
        else:
            times = np.arange(len(combined)) / 100
            turn = np.angle(np.sum(combined * np.exp(2j * np.pi * times / step)))
        phase = (turn / (2 * np.pi) * step) % step

        # Try all 16 places a bar could start: kick and new chords on one, backbeat on 3 or 2+4.
        def score(k):
            t0, bar = phase + k * step, 4 * beat
            back = max(at(snare, t0 + 2 * beat, bar),
                       (at(snare, t0 + beat, bar) + at(snare, t0 + 3 * beat, bar)) / 2)
            return at(kick, t0, bar) + 1.2 * back - .8 * at(snare, t0, bar) + 1.5 * at(change, t0, bar)

        k = max(range(16), key=score)
        return score(k), (phase + k * step) % (4 * beat)

    def backbeat(tempo):
        """Share of the bars with drums that have a snare on beat 3, or on both 2 and 4."""
        found = drums["snare"][1] if "snare" in drums else np.zeros(0)
        if len(found) < 8:
            return 0.0
        beat = 60 / tempo
        starts = np.arange(downbeat(tempo)[1], length - 4 * beat, 4 * beat)
        gap = np.abs(found[:, None, None] - (starts[:, None] + beat * np.arange(4))[None]).min(0) < .04
        busy = [((found >= s - .04) & (found < s + 4 * beat - .04)).any() for s in starts]
        # A bar next to one with a snare still counts, so half-empty bars lower the score.
        busy = np.convolve(busy, [1, 1, 1], "same") > 0
        good = gap[:, 2] | (gap[:, 1] & gap[:, 3])
        return float(good[busy].mean()) if busy.any() else 0.0

    if bpm:
        bpm = float(bpm)
    else:
        bpm = find_tempo(curves)
        # The same beat can be counted at half or double speed.
        # The right count has a backbeat in nearly every bar.
        fits = {t: backbeat(t) for t in (bpm, bpm / 2, bpm * 2) if t == bpm or 70 <= t <= 175}
        best = max(fits, key=fits.get)
        if fits[best] > fits[bpm] + .25 or (bpm < 100 and fits.get(bpm * 2, 0) > fits[bpm] - .1):
            bpm = best if fits[best] > fits[bpm] + .25 else bpm * 2
    if first is None:
        first = downbeat(bpm)[1]
    step = 15 / bpm

    spread = drift = 0.0
    if len(hits) >= 16:
        off = (hits - first + step / 2) % step - step / 2
        spread = float(np.median(np.abs(off)) * 1000)
        third = max(4, len(off) // 3)
        drift = float(abs(np.median(off[-third:]) - np.median(off[:third])) * 1000)
    return Grid(bpm, float(first), spread, drift)


def chroma(x: np.ndarray) -> np.ndarray:
    import librosa

    mono = librosa.resample(x.mean(1), orig_sr=SR, target_sr=22050)
    return librosa.feature.chroma_cqt(y=mono, sr=22050, hop_length=512)


def harmony_change(x: np.ndarray) -> np.ndarray:
    """How much the notes change at each 10 ms step."""
    c = chroma(x)
    total = np.concatenate([np.zeros((12, 1)), np.cumsum(c, 1)], 1)
    n, w = c.shape[1], 16
    i = np.arange(n)
    after = total[:, np.minimum(i + w, n)] - total[:, i]
    before = total[:, i] - total[:, np.maximum(i - w, 0)]
    diff = np.linalg.norm(after - before, axis=0) / w
    return np.interp(np.arange(0, len(x) / SR, .01), i * 512 / 22050, diff)


def find_key(x: np.ndarray) -> tuple[str, float]:
    """Best key, and how far ahead of the runner-up it is (0 to 1)."""
    c = chroma(x)
    profile = (c * c.sum(0)).sum(1)
    if profile.sum() < 1e-6:
        return "Unknown", 0.0
    scores = {}
    for name, shape in (("major", MAJOR), ("minor", MINOR)):
        for k in range(12):
            scores[f"{KEYS[name][k]} {name}"] = np.corrcoef(profile, np.roll(shape, k))[0, 1]
    ranked = sorted(scores, key=scores.get, reverse=True)
    return ranked[0], float(scores[ranked[0]] - scores[ranked[1]])


def find_sections(tracks, bar: float, bars: int) -> list[tuple[int, str]]:
    """(first bar, label) pairs, from which tracks play in each bar."""
    n = round(bar * SR)
    levels = []
    for t in tracks:
        v = np.array([rms(t.audio[round(b * bar * SR):round(b * bar * SR) + n]) for b in range(bars)])
        levels.append(np.clip(db(v / (np.percentile(v, 95) + 1e-9)) + 30, 0, 30) / 30)
    grid = np.array(levels).T
    drums = np.array([t.family in ("drums", "bass") for t in tracks])
    starts = [0]
    for b in range(2, bars - 1):
        after, before = grid[b:b + 2].mean(0), grid[b - 2:b].mean(0)
        # Sections nearly always start on a multiple of four bars, so ask for more proof elsewhere.
        if np.abs(after - before).mean() > (.12 if b % 4 == 0 else .3) and b - starts[-1] >= 2:
            starts.append(b)
    out, known = [], []
    for s, e in zip(starts, starts[1:] + [bars]):
        shape = grid[s:e].mean(0)
        beat_level = shape[drums].mean() if drums.any() else 1
        if shape.mean() < .12:
            label = "Tail"
        elif beat_level < .3:
            label = "Intro" if s == 0 else "Outro" if e == bars else "Break"
        else:
            for i, other in enumerate(known):
                if np.abs(other - shape).mean() < .2:
                    break
            else:
                i = len(known)
                known.append(shape)
            label = "Part " + chr(65 + min(i, 25))
        if not out or out[-1][1] != label:
            out.append((s + 1, label))
    return out
